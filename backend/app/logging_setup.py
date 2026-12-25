"""Process-wide logging for the API and the worker, with secrets kept out.

httpx logs every request URL at INFO, and NCBI takes its API key as a query
parameter, so every PubMed call wrote the key into the log in plain text. The
request lines are worth keeping — they are how a throttled or failing provider
is diagnosed — so the key is masked rather than the logger silenced.

The filter sits on the root handlers, not on a logger: a logger's filters do not
see records propagated up from its children, a handler's see everything it
writes. Uvicorn's own handlers are removed for the same reason: its access and
error lines went round the filter, with no time and no request id.
"""

from __future__ import annotations

import logging
import re
from contextvars import ContextVar

#: The id of the HTTP request being served, set by the middleware in
#: ``main.py``. "-" outside a request: the worker, a script, startup.
request_id: ContextVar[str] = ContextVar("request_id", default="-")

FORMAT = "%(asctime)s %(levelname)-8s [%(request_id)s] %(name)s: %(message)s"

#: A credential in a query string. Named parameters only, so an ordinary
#: ``key=`` in prose or a DOI is left alone.
_SECRET_PARAM_RE = re.compile(
    r"\b(api_key|apikey|access_token|token)=[^&\s\"']+", re.IGNORECASE
)

#: What Postgres quotes back in an error: the conflicting address, or every
#: column of the row it refused. asyncpg puts it in the exception's text. Up to
#: the next part of the error, because a quoted value may hold newlines.
_PG_DETAIL_RE = re.compile(
    r"^(DETAIL: +).*?(?=\n(?:HINT: |\[SQL: |\nThe above |\nDuring )|\Z)",
    re.MULTILINE | re.DOTALL,
)

#: What a reader searched for. Beside their IP address, on a health site, it is
#: not ours to keep. Access lines only: our own searches use ``q=`` too.
_SEARCH_PARAM_RE = re.compile(r"([?&]q=)[^&\s\"]+")


def _redact(text: str) -> str:
    return _PG_DETAIL_RE.sub(r"\1<redacted>", _SECRET_PARAM_RE.sub(r"\1=<redacted>", text))


class RedactSecrets(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Here because this filter already sits on every handler; the format
        # string needs the attribute on every record.
        record.request_id = request_id.get()
        message = record.getMessage()
        redacted = _redact(message)
        if record.name == "uvicorn.access":
            redacted = _SEARCH_PARAM_RE.sub(r"\1<redacted>", redacted)
        if redacted != message:
            # Replace the formatted message outright: the key usually sits in
            # ``args`` (httpx passes the URL object), not in ``msg``.
            record.msg, record.args = redacted, None
        if record.exc_info:
            # Formatters print ``exc_text`` when it is set, instead of
            # rendering the traceback again.
            record.exc_text = _redact(logging.Formatter().formatException(record.exc_info))
        return True


def configure_logging(level: int) -> None:
    logging.basicConfig(format=FORMAT)
    root = logging.getLogger()
    # Not left to ``basicConfig``, which does nothing when a handler exists.
    # Lambda installs one first, so every INFO line was dropped there.
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.access"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    for handler in root.handlers:
        if not any(isinstance(f, RedactSecrets) for f in handler.filters):
            handler.addFilter(RedactSecrets())
