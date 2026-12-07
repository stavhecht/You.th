"""Checking a "Sign in with Google" ID token.

The browser gets the token from Google Identity Services and posts it to
`/api/readers/google`. It is a JWT signed by Google; trusting it means checking
the signature against Google's published keys, that it was issued *for this
site* (`aud` is our client ID, or a token minted for any other site would sign
in here), by Google, unexpired, and that Google has verified the address.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import jwt

from app.security.auth import AuthError

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")

#: Module-level so the keys are cached across requests (PyJWKClient refetches
#: only for an unknown key id, which is how Google's key rotation reaches us).
_keys = jwt.PyJWKClient(GOOGLE_CERTS_URL, cache_keys=True, timeout=10)


class GoogleUnavailable(Exception):
    """Google's keys could not be fetched: our problem, not a bad token."""


@dataclass(frozen=True)
class GoogleIdentity:
    #: Google's permanent id for the account; the email can change, this cannot.
    sub: str
    email: str
    name: str | None
    #: The Workspace domain, present only for Workspace accounts.
    hosted_domain: str | None

    @property
    def google_owns_address(self) -> bool:
        """Whether Google is the authority for this address, not just a past check of it.

        Google's own guidance: an address on a Google account is current for
        Gmail and Workspace; any other address was verified once and may since
        belong to someone else. Only these may be linked to an existing account.
        """
        return self.email.endswith("@gmail.com") or self.hosted_domain is not None


def _verify(credential: str, client_id: str) -> GoogleIdentity:
    try:
        key = _keys.get_signing_key_from_jwt(credential)
    except jwt.PyJWKClientConnectionError as exc:
        raise GoogleUnavailable(str(exc)) from exc
    except jwt.PyJWTError as exc:
        raise AuthError("unusable Google token") from exc
    try:
        claims = jwt.decode(
            credential,
            key.key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=GOOGLE_ISSUERS,
            options={"require": ["exp", "iat", "aud", "iss", "sub", "email"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError("invalid Google token") from exc
    if claims.get("email_verified") is not True:
        raise AuthError("Google has not verified this address")
    return GoogleIdentity(
        sub=str(claims["sub"]),
        email=str(claims["email"]).strip().lower(),
        name=claims.get("name"),
        hosted_domain=claims.get("hd"),
    )


async def verify_google_token(credential: str, client_id: str) -> GoogleIdentity:
    """Raises AuthError for a bad token, GoogleUnavailable when Google is unreachable."""
    # The key fetch is blocking urllib; keep it off the event loop.
    return await asyncio.to_thread(_verify, credential, client_id)
