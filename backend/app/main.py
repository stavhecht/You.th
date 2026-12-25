"""FastAPI application factory.

Two surfaces mounted on one app, separated by prefix and by auth posture:

    /api/*                 public, unauthenticated, read-only
    /api/console/auth/*    unauthenticated (login must be reachable)
    /api/console/*         JWT required, enforced router-level

The separation is structural rather than conventional — public handlers live in
``api/public`` and cannot acquire an authenticated reviewer, console handlers
live behind a router-level dependency and cannot lose one.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import automation
from app.api.console import auth as console_auth
from app.api.console import contact as console_contact
from app.api.console import discovery as console_discovery
from app.api.console import media as console_media
from app.api.console import pipeline as console_pipeline
from app.api.console import research as console_research
from app.api.console import review as console_review
from app.api.console import social as console_social
from app.api.console import status as console_status
from app.api.public import contact as public_contact
from app.api.public import feed as public_feed
from app.api.public import media as public_media
from app.api.public import onboarding as public_onboarding
from app.api.public import readers as public_readers
from app.api.public import seo as public_seo
from app.config import get_settings
from app.db import dispose_engine, get_session_factory
from app.logging_setup import configure_logging, request_id
from app.security.auth import AuthError
from app.services.reader import ReaderError
from app.services.review import ReviewError
from app.social.schedule import CollectionScheduler

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    settings = get_settings()

    # Fail fast on an embedding-width mismatch rather than at the first
    # pgvector write. Skipped when a hosted provider has no key configured, so
    # the API can serve the public feed without embedding credentials. Ollama
    # needs no key, and building its provider makes no network call — only the
    # width is asserted here, so a stopped `ollama serve` does not block the API.
    is_local = settings.embedding_provider.lower() in ("ollama", "bedrock")
    if is_local or settings.voyage_api_key or settings.openai_api_key:
        from app.llm.embeddings.factory import build_embedding_provider

        build_embedding_provider(settings)
    else:
        logger.warning(
            "no embedding provider key configured; the pipeline will not run "
            "(the public feed and console are unaffected)"
        )

    # Queues what is due for the worker: the daily social collection, the weekly
    # social, product and retraction runs, and the trend scan. Nothing but this
    # timer runs in the API process. See `social/schedule.py`.
    collections = CollectionScheduler(settings, get_session_factory())
    collections.start()
    try:
        yield
    finally:
        await collections.stop()
        await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(logging.DEBUG if settings.debug else logging.INFO)

    # /docs lists every console route. Fine on a laptop, a map on a server.
    production = settings.environment == "production"
    app = FastAPI(
        title="You.th API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        """Three headers every API response can carry without breaking anything.

        ``nosniff`` matters most here: ``/api/media`` serves stored bytes, and
        the store decides their type from magic bytes so the browser must not
        second-guess it. Nothing under ``/api`` is meant to be framed, and no
        URL here should leak to a third party as a referrer.

        A Content-Security-Policy is deliberately not set: these responses are
        JSON and images, and the policy that matters is the SPA's, which is
        served by whatever hosts ``frontend/dist`` in production — not this app.
        """
        # One id per request, on every log line it causes and on the response,
        # so "it failed at 14:02" can be matched to what the server logged. A
        # proxy's id is kept if it is plain; anything else could forge log lines.
        given = request.headers.get("X-Request-ID", "")
        rid = given if given.isalnum() and len(given) <= 64 else secrets.token_hex(6)
        # Never reset: the server runs each request in a task, so in a context,
        # of its own, and it writes the access line after this returns.
        request_id.set(rid)
        try:
            response = await call_next(request)
        except Exception:
            # Answered here because an error that leaves the app is answered by
            # Starlette and logged by the server, neither of which has the id.
            # In the message too: Lambda's log format is not ours.
            logger.exception(
                "request %s failed: %s %s", rid, request.method, request.url.path
            )
            response = JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"detail": "Internal Server Error"},
            )
        response.headers["X-Request-ID"] = rid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    app.include_router(public_feed.router, prefix="/api")                      # app client
    app.include_router(public_readers.router, prefix="/api")                  # accounts
    app.include_router(public_onboarding.router, prefix="/api")               # the quiz
    app.include_router(public_contact.router, prefix="/api")                  # let us know
    # Stored images, read from `media_objects`. A router rather than the
    # StaticFiles mount this replaced, because the bytes are in the database —
    # see services/media.py. Unauthenticated by design: these images are
    # embedded in published articles, so every reader fetches them. Uploading
    # is the console-only half and lives on the authenticated router below.
    #
    # Under /api rather than a /media of its own because the dev proxy and any
    # deployment already route that prefix — media needs no new rule in either
    # place, and article documents hold these paths verbatim.
    app.include_router(public_media.router, prefix="/api")                     # images
    app.include_router(public_seo.router, prefix="/api")                       # crawlers
    app.include_router(console_auth.auth_router, prefix="/api/console")       # login
    # Reviewer-only from here on, each router carrying the auth dependency. In
    # the order the routes sat in the one file they came from.
    for console in (console_review, console_media, console_pipeline, console_contact,
                    console_discovery, console_status):
        app.include_router(console.router, prefix="/api/console")
    app.include_router(console_research.router, prefix="/api/console")        # research
    app.include_router(console_social.router, prefix="/api/console")          # social, products
    # n8n. Shared-secret auth, and 404 throughout while no token is configured.
    app.include_router(automation.router, prefix="/api")                       # n8n

    @app.exception_handler(ReviewError)
    async def _review_error(_: Request, exc: ReviewError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)}
        )

    @app.exception_handler(ReaderError)
    async def _reader_error(_: Request, exc: ReaderError) -> JSONResponse:
        # Same treatment as ReviewError: an illegal operation on your own data
        # is a conflict, and the message is safe to show because it can only
        # describe the caller's own account.
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)}
        )

    @app.exception_handler(AuthError)
    async def _auth_error(_request: Request, _exc: AuthError) -> JSONResponse:
        # Deliberately generic: never tell the client which half of the
        # credential was wrong.
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Not authenticated"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    return app


app = create_app()
