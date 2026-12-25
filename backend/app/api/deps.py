"""FastAPI dependencies: database sessions and the auth gate."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator, Callable
from datetime import timedelta
from functools import cache
from typing import Annotated

from fastapi import BackgroundTasks, Depends, HTTPException, Path, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas_base import UUID_PATTERN
from app.config import Settings, get_settings
from app.db import QUEUED_WORK, get_session_factory
from app.domain.enums import UserRole
from app.domain.models import Reader, User
from app.security.auth import (
    AuthenticatedReader,
    AuthenticatedReviewer,
    AuthError,
    decode_reader_token,
    decode_reviewer_token,
    password_unchanged,
)
from app.security.login_throttle import (
    ACCOUNT_BUDGET,
    Budget,
    InMemoryLoginThrottle,
    LoginThrottle,
    PostgresLoginThrottle,
)
from app.security.spend_throttle import (
    InMemorySpendThrottle,
    PostgresSpendThrottle,
    SpendThrottle,
)
from app.serverless.launch import start_worker

bearer_scheme = HTTPBearer(auto_error=False)

#: One generic message for every authentication failure. Distinguishing
#: "expired" from "malformed" from "unknown user" tells an attacker which half
#: of their guess was right.
_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


async def get_session() -> AsyncGenerator[AsyncSession]:
    """Request-scoped session, committed on success and rolled back on error."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
    if session.info.get(QUEUED_WORK):
        # Serverless only (a no-op otherwise): the worker is not running until
        # something starts it, and only after the commit can it see the row.
        await start_worker(get_settings())


# scope="function": commit before the response is sent. FastAPI's default runs
# the exit code afterwards, so a failed commit still answered 2xx.
#: A row id in the URL. Malformed ones answer 422 before any handler runs.
IdPath = Annotated[str, Path(pattern=UUID_PATTERN)]

SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]
SettingsDep = Annotated[Settings, Depends(get_settings)]

def _login_throttle(
    scope: str, account_budget: Budget = ACCOUNT_BUDGET
) -> Callable[[], LoginThrottle]:
    """One throttle per endpoint group, built on first use.

    Process-wide, because the counters *are* the state — a per-request instance
    would forget every failure the moment it answered. In the serverless
    deployment the state is in Postgres instead (``PostgresLoginThrottle``),
    because every Lambda container is a process of its own. Injected as a
    dependency rather than imported at the call site so a test can override it.
    """

    @cache
    def get() -> LoginThrottle:
        if get_settings().deployment == "serverless":
            return PostgresLoginThrottle(
                scope, get_session_factory(), account_budget=account_budget
            )
        return InMemoryLoginThrottle(account_budget=account_budget)

    return get


get_login_throttle = _login_throttle("console_login")


LoginThrottleDep = Annotated[LoginThrottle, Depends(get_login_throttle)]

#: A **separate** counter for the reader login, not the console's.
#:
#: One shared instance would make the two endpoints each other's denial of
#: service: readers and reviewers arrive from the same office NAT, and enough
#: failed reader logins would lock the console out of its own IP budget. The
#: budgets protect the same process, but they are not the same budget.
get_reader_login_throttle = _login_throttle("reader_login")


ReaderLoginThrottleDep = Annotated[LoginThrottle, Depends(get_reader_login_throttle)]

#: And a third for the contact form, for the same reason again.
#:
#: It is not a login — nothing is being guessed — but it is the other
#: unauthenticated write on the public surface, and the same token bucket is
#: the right shape: an escalating, expiring, reject-don't-sleep budget per IP
#: and per address. Sharing the reader-login instance would let a burst of
#: messages lock someone out of their own account.
get_contact_throttle = _login_throttle("contact")


ContactThrottleDep = Annotated[LoginThrottle, Depends(get_contact_throttle)]

#: And a fourth for signup, kept apart for the same reason: it hashes a password
#: on every call, so unthrottled it is the CPU amplifier the login throttle
#: exists to close, and sharing the reader-login budget would let a burst of
#: signups lock readers out of their own accounts.
get_signup_throttle = _login_throttle("signup")


SignupThrottleDep = Annotated[LoginThrottle, Depends(get_signup_throttle)]

#: And one for "forgot your password", apart for the same reason: every request
#: can send an email, and a burst must not lock anyone out of signing in.
#: Three per address an hour, not the login's twenty per quarter hour: each one
#: mails a stranger through the Gmail account the contact form shares, and a
#: real reader needs one link, maybe two.
RESET_BUDGET = Budget(max_failures=3, window=timedelta(hours=1))
get_password_reset_throttle = _login_throttle("password_reset", account_budget=RESET_BUDGET)


PasswordResetThrottleDep = Annotated[LoginThrottle, Depends(get_password_reset_throttle)]

#: The desk's "forgot your password", apart from the readers' for the reason
#: every counter here is apart: a burst on the public form must not stop a
#: reviewer getting their link.
get_reviewer_reset_throttle = _login_throttle("reviewer_reset", account_budget=RESET_BUDGET)


ReviewerResetThrottleDep = Annotated[LoginThrottle, Depends(get_reviewer_reset_throttle)]

#: And a fourth counter, of a different kind, for regenerating article imagery.
#:
#: Not a ``LoginThrottle`` instance, because it is not counting the same thing.
#: The three above count *failures* on unauthenticated endpoints and are keyed
#: by IP and address; this one counts *renders asked for* on an authenticated one and
#: is keyed by reviewer id. What it protects is the project's inference credit
#: rather than the process — regenerate is the only console action that bills
#: an external provider per press. See ``security/spend_throttle.py``.
@cache
def get_illustration_throttle() -> SpendThrottle:
    if get_settings().deployment == "serverless":
        return PostgresSpendThrottle("illustration", get_session_factory())
    return InMemorySpendThrottle()


IllustrationThrottleDep = Annotated[SpendThrottle, Depends(get_illustration_throttle)]


def too_many_attempts(retry_after: float, detail: str) -> HTTPException:
    """The 429 a throttled login, signup or contact route answers with."""
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=detail,
        headers={"Retry-After": str(max(1, int(retry_after)))},
    )


def client_ip(request: Request) -> str:
    """The socket peer, and deliberately nothing else.

    ``X-Forwarded-For`` is attacker-controlled until a trusted proxy overwrites
    it. Reading it here would let anyone mint a fresh identity per request and
    bypass the IP budget entirely — worse than no limit, because the endpoint
    would look protected. Nothing sits in front of uvicorn today, so the socket
    peer is the truth.

    Behind a load balancer this must become the forwarded address, via
    ``uvicorn --proxy-headers --forwarded-allow-ips=<balancer>`` so Starlette
    trusts the header only from the balancer (DESIGN.md §10). Until then, one
    bucket for anything with no peer address, which no real request has.

    On Lambda (the serverless deployment) Mangum sets the peer to API Gateway's
    ``requestContext.http.sourceIp``, the address that opened the connection,
    which a client cannot forge. That is why the browser calls API Gateway
    directly there: a request proxied through Amplify would arrive from
    Amplify's address, and every visitor would share one budget.
    """
    return request.client.host if request.client else "unknown"


ClientIpDep = Annotated[str, Depends(client_ip)]

#: The least time a "forgot your password" answer takes in the serverless
#: deployment. Lambda (Mangum) returns a response only after its background
#: tasks, so the reset email's send time would show which addresses have an
#: account. Both branches finish at this mark instead.
#: shortcut: a send slower than this still shows; raise it if Gmail sends are
#: measured above it.
EQUAL_ANSWER_SECONDS = 3.0


def answer_in_equal_time(
    background: BackgroundTasks, settings: Settings, started: float
) -> None:
    """Queue last, after any email: background tasks run in order."""
    if settings.deployment == "serverless":
        background.add_task(_sleep_until, started + EQUAL_ANSWER_SECONDS)


async def _sleep_until(deadline: float) -> None:
    await asyncio.sleep(max(0.0, deadline - time.monotonic()))


async def require_reviewer(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> AuthenticatedReviewer:
    """Auth gate for every console route.

    Applied at the router level in each ``api/console/`` module, not per handler —
    a router-level dependency cannot be forgotten when someone adds a route.

    Re-loads the user rather than trusting the token's claims, so a deactivated
    reviewer stops authenticating immediately rather than at token expiry.
    """
    if credentials is None or not credentials.credentials:
        raise _UNAUTHORIZED

    try:
        user_id, fingerprint = decode_reviewer_token(
            credentials.credentials, settings.jwt_secret
        )
    except AuthError:
        raise _UNAUTHORIZED from None

    result = await session.execute(
        select(User).where(User.id == user_id, User.is_active.is_(True))
    )
    user = result.scalar_one_or_none()
    # A token from before the last password change: changing it signs out
    # every other session, which is the point of changing it.
    if user is None or not password_unchanged(fingerprint, user.password_hash):
        raise _UNAUTHORIZED

    return AuthenticatedReviewer(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=UserRole(user.role),
    )


ReviewerDep = Annotated[AuthenticatedReviewer, Depends(require_reviewer)]


async def _resolve_reader(
    session: AsyncSession,
    settings: Settings,
    credentials: HTTPAuthorizationCredentials | None,
) -> AuthenticatedReader | None:
    """Shared body of the two reader gates. Returns None for any failure."""
    if credentials is None or not credentials.credentials:
        return None

    try:
        reader_id, fingerprint = decode_reader_token(
            credentials.credentials, settings.jwt_secret
        )
    except AuthError:
        return None

    result = await session.execute(
        select(Reader).where(Reader.id == reader_id, Reader.is_active.is_(True))
    )
    reader = result.scalar_one_or_none()
    if reader is None:
        return None
    # A token from before the last password change: a reset signs out every device.
    if not password_unchanged(fingerprint, reader.password_hash):
        return None

    return AuthenticatedReader(
        id=reader.id,
        email=reader.email,
        display_name=reader.display_name,
        email_verified=reader.email_verified_at is not None,
    )


async def require_reader(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> AuthenticatedReader:
    """Auth gate for a reader's own data — their profile, folders and saves.

    Re-loads the reader for the same reason ``require_reviewer`` does: a
    deactivated account must stop authenticating immediately rather than at
    token expiry, and a reader token lasts thirty days.
    """
    reader = await _resolve_reader(session, settings, credentials)
    if reader is None:
        raise _UNAUTHORIZED
    return reader


async def optional_reader(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> AuthenticatedReader | None:
    """The feed's gate: signed in personalises the order, signed out still works.

    **Never raises.** A stale or malformed token on the public feed has to
    degrade to the anonymous feed rather than to a 401 — the alternative is a
    reader whose month-old token has expired seeing an error page where the
    site used to be, on a surface that requires no account at all.
    """
    return await _resolve_reader(session, settings, credentials)


ReaderDep = Annotated[AuthenticatedReader, Depends(require_reader)]
OptionalReaderDep = Annotated[AuthenticatedReader | None, Depends(optional_reader)]
