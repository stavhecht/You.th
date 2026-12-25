"""Credentials in logged URLs are masked, and nothing else is touched."""

from __future__ import annotations

import logging
import logging.config
import sys
from collections.abc import Iterator

import asyncpg
import pytest
from fastapi.testclient import TestClient
from uvicorn.config import LOGGING_CONFIG

from app.db import create_engine
from app.logging_setup import RedactSecrets, configure_logging
from app.main import create_app


def _record(msg: str, *args: object) -> logging.LogRecord:
    return logging.LogRecord("httpx", logging.INFO, __file__, 1, msg, args, None)


def test_a_key_in_the_url_args_is_masked() -> None:
    """httpx passes the URL as an argument, not in the message template."""
    record = _record(
        "HTTP Request: %s %s",
        "GET",
        "https://eutils.ncbi.nlm.nih.gov/esearch.fcgi?db=pubmed&api_key=60242d7a&retmode=json",
    )

    RedactSecrets().filter(record)

    message = record.getMessage()
    assert "60242d7a" not in message
    assert "api_key=<redacted>&retmode=json" in message


def test_a_record_without_a_secret_is_left_as_it_was() -> None:
    record = _record("claim %r: %d raw -> %d deduped", "reduces stress", 59, 48)

    RedactSecrets().filter(record)

    assert record.args == ("reduces stress", 59, 48)


def test_an_ordinary_key_word_is_not_a_secret() -> None:
    record = _record("sorted by key=relevance for monkey=1")

    RedactSecrets().filter(record)

    assert record.getMessage() == "sorted by key=relevance for monkey=1"


# --- request ids ----------------------------------------------------------------


def test_every_record_carries_the_request_id_the_format_prints() -> None:
    from app.logging_setup import FORMAT, request_id

    record = _record("hello")
    token = request_id.set("abc123")
    try:
        RedactSecrets().filter(record)
    finally:
        request_id.reset(token)

    assert "[abc123]" in logging.Formatter(FORMAT).format(record)


def test_a_response_names_its_request_and_a_forged_id_is_replaced() -> None:
    with TestClient(create_app()) as http:
        minted = http.get("/api/robots.txt").headers["X-Request-ID"]
        kept = http.get("/api/robots.txt", headers={"X-Request-ID": "proxy42"})
        forged = http.get("/api/robots.txt", headers={"X-Request-ID": "x y\tINFO fake line"})

    assert minted.isalnum() and len(minted) == 12
    assert kept.headers["X-Request-ID"] == "proxy42"
    assert forged.headers["X-Request-ID"] != "x y\tINFO fake line"


# --- what a traceback or an access line may hold ----------------------------------


def _logged_error(exc: Exception) -> str:
    try:
        raise exc
    except Exception:
        record = _record("it failed")
        record.exc_info = sys.exc_info()
    RedactSecrets().filter(record)
    return logging.Formatter("%(message)s").format(record)


def test_a_key_in_a_traceback_is_masked() -> None:
    """httpx puts the URL in the exception's own text, which no message holds."""
    text = _logged_error(RuntimeError("500 for url 'https://x.gov/e?api_key=60242d7a&a=1'"))

    assert "60242d7a" not in text
    assert "Traceback" in text and "api_key=<redacted>&a=1" in text


def test_the_row_postgres_quotes_in_an_error_is_masked() -> None:
    """asyncpg's text carries DETAIL: the address, or the whole failing row."""
    error = asyncpg.UniqueViolationError("duplicate key value")
    error.detail = "Failing row contains (a@b.example, line one\nline two)."
    error.hint = "keep me"

    text = _logged_error(error)

    assert "a@b.example" not in text and "line two" not in text
    assert "duplicate key value" in text and "keep me" in text


@pytest.mark.parametrize("pooled", [True, False])  # False: the Lambda's engine
def test_sql_parameters_stay_out_of_errors(pooled: bool) -> None:
    engine = create_engine("postgresql+asyncpg://u:p@localhost/x", pooled=pooled)

    assert engine.sync_engine.hide_parameters


def test_a_readers_search_is_masked_in_the_access_log_only() -> None:
    args = ("1.2.3.4:0", "GET", "/api/feed?limit=24&q=panic+attacks&subject=mind", "1.1", 200)
    access = _record('%s - "%s %s HTTP/%s" %d', *args)
    access.name = "uvicorn.access"
    outbound = _record("GET https://news.example/search?q=creatine")

    RedactSecrets().filter(access)
    RedactSecrets().filter(outbound)

    assert "limit=24&q=<redacted>&subject=mind" in access.getMessage()
    assert outbound.getMessage().endswith("?q=creatine")  # our own query, worth keeping


# --- the handlers other people install ---------------------------------------------


@pytest.fixture
def clean_loggers() -> Iterator[None]:
    """Put back what ``configure_logging`` changes process-wide."""
    loggers = [logging.getLogger(name) for name in ("", "uvicorn", "uvicorn.access")]
    before = [(lg, lg.handlers[:], lg.level, lg.propagate) for lg in loggers]
    yield
    for logger, handlers, level, propagate in before:
        logger.handlers[:], logger.propagate = handlers, propagate
        logger.setLevel(level)


def test_the_level_applies_when_a_handler_is_already_there(clean_loggers: None) -> None:
    """Lambda installs a root handler first, which makes ``basicConfig`` a no-op."""
    root = logging.getLogger()
    root.handlers[:] = [logging.NullHandler()]
    root.setLevel(logging.WARNING)

    configure_logging(logging.INFO)

    assert root.level == logging.INFO


def test_uvicorns_lines_go_through_our_handler(clean_loggers: None) -> None:
    logging.config.dictConfig(LOGGING_CONFIG)

    configure_logging(logging.INFO)

    for name in ("uvicorn", "uvicorn.access"):
        assert logging.getLogger(name).handlers == []
        assert logging.getLogger(name).propagate


def test_a_crash_names_its_request_in_the_response_and_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app()

    @app.get("/api/boom")
    async def boom() -> None:
        raise RuntimeError("probe")

    # Raises here if the error escapes the app, where no id could reach it.
    with TestClient(app) as http:
        response = http.get("/api/boom", headers={"X-Request-ID": "abc123"})

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "abc123"
    assert "probe" not in response.text
    crash = next(r for r in caplog.records if r.levelno == logging.ERROR)
    assert "abc123" in crash.getMessage() and crash.exc_info
