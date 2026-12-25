"""Reader accounts. Public, self-service, and strictly about the reader's own data.

Mounted under ``/api/readers``. Every route here either creates a session or
operates on the caller's own row — there is no listing endpoint, no lookup by
id, and nothing that can see another reader.

The login here is a copy of the console's in structure and deliberately so: the
throttle is checked **before** the lookup and before any hashing, failures are
counted for unknown addresses exactly as for wrong passwords, and both branches
cost one Argon2 verification. Those three properties are what stop the endpoint
being a CPU amplifier and an account-existence oracle, and each of them is
invisible in a behavioural test — see the note in
``app/security/login_throttle.py``.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    ClientIpDep,
    IdPath,
    PasswordResetThrottleDep,
    ReaderDep,
    ReaderLoginThrottleDep,
    SessionDep,
    SettingsDep,
    SignupThrottleDep,
    answer_in_equal_time,
    too_many_attempts,
)
from app.api.public.schemas import (
    CreateFolderRequest,
    DeleteAccountRequest,
    FolderOut,
    ForgotPasswordRequest,
    GoogleSignInRequest,
    ReaderLoginRequest,
    ReaderOut,
    ReaderTokenResponse,
    ResetPasswordRequest,
    SavedPageOut,
    SaveRequest,
    SignupRequest,
    UpdateReaderRequest,
    VerifyEmailRequest,
)
from app.api.schemas_base import UUID_PATTERN
from app.config import Settings
from app.domain.models import Reader
from app.security.auth import (
    AuthError,
    check_password,
    create_reader_token,
    create_reset_token,
    create_verify_token,
    equalise_timing,
    password_unchanged,
    reset_token_subject,
    verify_token_subject,
)
from app.security.google import GoogleUnavailable, verify_google_token
from app.services.notify import password_reset_email, send_email, verification_email
from app.services.onboarding import OnboardingService, onboarding_required
from app.services.reader import (
    EmailAlreadyRegistered,
    ReaderError,
    ReaderService,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/readers", tags=["readers"])

_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Incorrect email or password",
    headers={"WWW-Authenticate": "Bearer"},
)


def _conflict(exc: ReaderError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


# --- session ---------------------------------------------------------------


@router.post("/signup", response_model=ReaderTokenResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    payload: SignupRequest,
    session: SessionDep,
    settings: SettingsDep,
    throttle: SignupThrottleDep,
    ip: ClientIpDep,
    background: BackgroundTasks,
) -> ReaderTokenResponse:
    """Create an account and sign in with it.

    Returns a token rather than 201-and-go-log-in: the form that posts here is
    "build my feed", and bouncing someone to a login screen immediately after
    they typed their password is a step with no purpose.

    Throttled before the password is hashed, like ``/login``. Every attempt
    counts, taken or not: a successful signup is what a bot repeats.
    """
    retry_after = await throttle.retry_after(ip=ip, email=payload.email)
    if retry_after is not None:
        raise too_many_attempts(retry_after, "Too many attempts. Try again later.")
    await throttle.record_failure(ip=ip, email=payload.email)

    try:
        reader = await ReaderService(session).signup(
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
            newsletter=payload.newsletter,
        )
    except EmailAlreadyRegistered as exc:
        # 409 with a plain message, unlike login's deliberately-generic 401.
        # Signup cannot hide that an address is taken — the endpoint's whole
        # job is to say so — and pretending otherwise just produces an account
        # the reader cannot use and cannot diagnose.
        raise _conflict(exc) from None

    _mail_verification(reader, settings, background)
    token, expires_in = create_reader_token(
        reader.id, settings.jwt_secret, reader.password_hash
    )
    return ReaderTokenResponse(access_token=token, expires_in=expires_in)


# --- confirming the email address --------------------------------------------


def _mail_verification(reader: Reader, settings: Settings, background: BackgroundTasks) -> None:
    """After the response, like every other email: never delays or fails the request."""
    token = create_verify_token(reader.id, reader.email, settings.jwt_secret)
    link = f"{settings.public_site_url.rstrip('/')}/verify?token={token}"
    background.add_task(
        send_email,
        verification_email(reader.email, link, settings),
        settings,
        "verification email",
    )


@router.post("/verify", status_code=status.HTTP_204_NO_CONTENT)
async def verify_email(
    payload: VerifyEmailRequest, session: SessionDep, settings: SettingsDep
) -> None:
    """Confirm the address a signup link was mailed to. Opening it twice is fine.

    Not throttled, like ``/password/reset``: a bad link costs one signature check.
    """
    try:
        reader_id, email = verify_token_subject(payload.token, settings.jwt_secret)
        reader = await ReaderService(session).get(reader_id)
    except (AuthError, ReaderError):
        raise _EXPIRED_VERIFY_LINK from None
    if reader.email != email:
        raise _EXPIRED_VERIFY_LINK
    if reader.email_verified_at is None:
        reader.email_verified_at = datetime.now(UTC)
        await session.flush()
        logger.info("reader %s confirmed their email", reader.id)


@router.post("/verify/resend", status_code=status.HTTP_202_ACCEPTED)
async def resend_verification(
    reader: ReaderDep,
    session: SessionDep,
    settings: SettingsDep,
    throttle: PasswordResetThrottleDep,
    ip: ClientIpDep,
    background: BackgroundTasks,
) -> dict[str, str]:
    """Mail the link again. Shares the forgot-password budget: three an hour per
    address, because each press sends mail through the same account."""
    retry_after = await throttle.retry_after(ip=ip, email=reader.email)
    if retry_after is not None:
        raise too_many_attempts(retry_after, "Too many attempts. Try again later.")
    await throttle.record_failure(ip=ip, email=reader.email)
    _mail_verification(await ReaderService(session).get(reader.id), settings, background)
    return {"status": "sent"}


@router.post("/login", response_model=ReaderTokenResponse)
async def login(
    payload: ReaderLoginRequest,
    session: SessionDep,
    settings: SettingsDep,
    throttle: ReaderLoginThrottleDep,
    ip: ClientIpDep,
) -> ReaderTokenResponse:
    email = payload.email

    retry_after = await throttle.retry_after(ip=ip, email=email)
    if retry_after is not None:
        raise too_many_attempts(retry_after, "Too many attempts. Try again later.")

    reader = await ReaderService(session).by_email(email)

    if reader is None:
        await equalise_timing()
        await throttle.record_failure(ip=ip, email=email)
        raise _INVALID_CREDENTIALS

    if not await check_password(payload.password, reader.password_hash):
        await throttle.record_failure(ip=ip, email=email)
        raise _INVALID_CREDENTIALS

    await throttle.record_success(ip=ip, email=email)
    token, expires_in = create_reader_token(
        reader.id, settings.jwt_secret, reader.password_hash
    )
    return ReaderTokenResponse(access_token=token, expires_in=expires_in)


# --- sign in with Google -----------------------------------------------------


@router.get("/google")
async def google_config(settings: SettingsDep) -> dict[str, str | None]:
    """The Client ID the browser needs for the Google button; null when switched off."""
    return {"clientId": settings.google_client_id or None}


@router.post("/google", response_model=ReaderTokenResponse)
async def google_sign_in(
    payload: GoogleSignInRequest,
    session: SessionDep,
    settings: SettingsDep,
    throttle: ReaderLoginThrottleDep,
    ip: ClientIpDep,
) -> ReaderTokenResponse:
    """Sign in, or sign up, with a Google ID token. See `security/google.py`.

    Throttled per IP only (`email=ip` keeps the account key per caller too):
    the address is unknown until the token checks out, and a shared key such
    as "" would let anyone's bad tokens lock out everyone's Google sign-in. A
    valid token cannot be guessed, so only failures are counted, like /login.
    """
    if not settings.google_client_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Google sign-in is not set up")
    retry_after = await throttle.retry_after(ip=ip, email=ip)
    if retry_after is not None:
        raise too_many_attempts(retry_after, "Too many attempts. Try again later.")

    try:
        identity = await verify_google_token(payload.credential, settings.google_client_id)
    except GoogleUnavailable as exc:
        # Loud: this is our outage, and a 401 would tell the reader their
        # Google account is the problem.
        logger.error("Google sign-in unavailable, keys not fetched: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Google sign-in is unavailable right now. Try again, or use your password.",
        ) from None
    except AuthError:
        await throttle.record_failure(ip=ip, email=ip)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Google sign-in did not work. Try again."
        ) from None

    try:
        reader = await ReaderService(session).from_google(identity)
    except EmailAlreadyRegistered as exc:
        raise _conflict(exc) from None

    await throttle.record_success(ip=ip, email=ip)
    token, expires_in = create_reader_token(
        reader.id, settings.jwt_secret, reader.password_hash
    )
    return ReaderTokenResponse(access_token=token, expires_in=expires_in)


# --- forgotten password ------------------------------------------------------

_EXPIRED_VERIFY_LINK = HTTPException(
    status_code=status.HTTP_400_BAD_REQUEST,
    detail="This link has expired. Ask for a new one from your account page.",
)

_EXPIRED_LINK = HTTPException(
    status_code=status.HTTP_400_BAD_REQUEST,
    detail="This reset link has expired or was already used",
)


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
    payload: ForgotPasswordRequest,
    session: SessionDep,
    settings: SettingsDep,
    throttle: PasswordResetThrottleDep,
    ip: ClientIpDep,
    background: BackgroundTasks,
) -> dict[str, str]:
    """Email a reset link if the address has an account.

    The answer is the same either way, so the endpoint does not reveal which
    addresses are registered. The email goes out after the response, so its
    send time cannot tell them apart either. Every request counts against the
    throttle, because every one can send mail.
    """
    started = time.monotonic()
    retry_after = await throttle.retry_after(ip=ip, email=payload.email)
    if retry_after is not None:
        raise too_many_attempts(retry_after, "Too many attempts. Try again later.")
    await throttle.record_failure(ip=ip, email=payload.email)

    reader = await ReaderService(session).by_email(payload.email)
    if reader is not None:
        token = create_reset_token(reader.id, reader.password_hash, settings.jwt_secret)
        link = f"{settings.public_site_url.rstrip('/')}/forgot-password?token={token}"
        background.add_task(
            send_email,
            password_reset_email(reader.email, link, settings),
            settings,
            "password reset email",
        )
    answer_in_equal_time(background, settings, started)
    return {"status": "sent if the account exists"}


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    payload: ResetPasswordRequest,
    session: SessionDep,
    settings: SettingsDep,
) -> None:
    """Set a new password from an emailed link. The link then stops working.

    Not throttled, on purpose: a bad token costs one signature check, and the
    slow password hash runs only after a valid emailed link. A throttle here had
    no email to key on, so every reset on the site shared one counter.
    """
    try:
        reader_id, fingerprint = reset_token_subject(payload.token, settings.jwt_secret)
        service = ReaderService(session)
        reader = await service.get(reader_id)
    except (AuthError, ReaderError):
        raise _EXPIRED_LINK from None
    if not password_unchanged(fingerprint, reader.password_hash):
        raise _EXPIRED_LINK
    await service.set_password(reader, payload.password)


# --- profile ---------------------------------------------------------------


async def reader_out(row: Reader, session: AsyncSession) -> ReaderOut:
    return ReaderOut(
        id=row.id,
        email=row.email,
        display_name=row.display_name,
        newsletter=row.newsletter,
        email_verified=row.email_verified_at is not None,
        onboarding_required=onboarding_required(row),
        personalised=bool(await OnboardingService(session).picks(row.id)),
    )


@router.get("/me", response_model=ReaderOut)
async def me(reader: ReaderDep, session: SessionDep) -> ReaderOut:
    """The caller's own account. Also how the client re-validates a stored token."""
    row = await ReaderService(session).get(reader.id)
    return await reader_out(row, session)


@router.patch("/me", response_model=ReaderOut)
async def update_me(
    payload: UpdateReaderRequest, reader: ReaderDep, session: SessionDep
) -> ReaderOut:
    row = await ReaderService(session).update_profile(
        reader.id,
        display_name=payload.display_name,
        newsletter=payload.newsletter,
    )
    return await reader_out(row, session)


# --- your data ------------------------------------------------------------
#
# The two routes a privacy notice promises: a copy of what we hold, and
# erasure. Both act on the caller's own row only — the subject comes from the
# token, never from the path — so neither can be pointed at someone else.


@router.get("/me/export")
async def export_me(reader: ReaderDep, session: SessionDep) -> JSONResponse:
    """A machine-readable copy of the account, as a file download.

    ``Content-Disposition: attachment`` so the browser saves it rather than
    rendering it, and ``no-store`` so no cache between here and the reader
    keeps a copy of someone's account data.
    """
    data = await ReaderService(session).export(reader.id)
    return JSONResponse(
        content=jsonable_encoder({"format": "you.th-reader-export/1", **data}),
        headers={
            "Content-Disposition": 'attachment; filename="youth-account-data.json"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(
    payload: DeleteAccountRequest,
    reader: ReaderDep,
    session: SessionDep,
    throttle: ReaderLoginThrottleDep,
    ip: ClientIpDep,
) -> None:
    """Erase the caller's account after re-checking their password.

    The password check goes through the **reader login throttle**, keyed the
    same way, before any hashing. Without it, a stolen token would turn this
    route into an unthrottled password oracle for the account it belongs to —
    the one thing ``/login`` is built not to be.
    """
    retry_after = await throttle.retry_after(ip=ip, email=reader.email)
    if retry_after is not None:
        raise too_many_attempts(retry_after, "Too many attempts. Try again later.")

    service = ReaderService(session)
    row = await service.get(reader.id)
    if not await check_password(payload.password, row.password_hash):
        await throttle.record_failure(ip=ip, email=reader.email)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="That password is not right."
        )

    await throttle.record_success(ip=ip, email=reader.email)
    await service.delete_account(reader.id)


# --- folders and saves -----------------------------------------------------


@router.get("/folders", response_model=list[FolderOut])
async def folders(reader: ReaderDep, session: SessionDep) -> list[FolderOut]:
    rows = await ReaderService(session).folders(reader.id)
    return [FolderOut(**row) for row in rows]


@router.post("/folders", response_model=FolderOut, status_code=status.HTTP_201_CREATED)
async def create_folder(
    payload: CreateFolderRequest, reader: ReaderDep, session: SessionDep
) -> FolderOut:
    service = ReaderService(session)
    try:
        folder = await service.create_folder(reader.id, payload.name)
    except ReaderError as exc:
        raise _conflict(exc) from None
    return FolderOut(id=folder.id, name=folder.name, count=0)


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_folder(
    folder_id: IdPath, reader: ReaderDep, session: SessionDep
) -> None:
    try:
        await ReaderService(session).delete_folder(reader.id, folder_id)
    except ReaderError as exc:
        raise _conflict(exc) from None


@router.get("/saved", response_model=SavedPageOut)
async def saved(
    reader: ReaderDep,
    session: SessionDep,
    folder_id: Annotated[str | None, Query(alias="folderId", pattern=UUID_PATTERN)] = None,
) -> SavedPageOut:
    """The reader's shelf, plus the folder tabs above it, in one request."""
    service = ReaderService(session)
    return SavedPageOut(
        folders=[FolderOut(**row) for row in await service.folders(reader.id)],
        items=await service.saved_cards(reader.id, folder_id),  # type: ignore[arg-type]
    )


@router.get("/saved/slugs", response_model=dict[str, str])
async def saved_slugs(reader: ReaderDep, session: SessionDep) -> dict[str, str]:
    """``{slug: folderId}``, so a page of tiles knows its own state at once.

    Deliberately not merged into the feed response: the feed is public,
    cacheable and identical for everyone, and folding a per-reader field into
    it would make it neither.
    """
    return await ReaderService(session).saved_slugs(reader.id)


@router.put("/saved/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def save_article(
    slug: str, payload: SaveRequest, reader: ReaderDep, session: SessionDep
) -> None:
    """Put a published article on a shelf. Idempotent; re-saving moves it."""
    try:
        await ReaderService(session).save(reader.id, slug, payload.folder_id)
    except ReaderError as exc:
        raise _conflict(exc) from None


@router.delete("/saved/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def unsave_article(slug: str, reader: ReaderDep, session: SessionDep) -> None:
    try:
        await ReaderService(session).unsave(reader.id, slug)
    except ReaderError as exc:
        raise _conflict(exc) from None
