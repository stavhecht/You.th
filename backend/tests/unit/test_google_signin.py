"""Sign in with Google: which ID tokens are trusted, and which accounts may be linked."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

import app.security.google as google
from app.security.auth import AuthError

CLIENT_ID = "our-client.apps.googleusercontent.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def google_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Our throwaway key stands in for Google's published ones."""
    signing_key = SimpleNamespace(key=KEY.public_key())
    keys = SimpleNamespace(get_signing_key_from_jwt=lambda _: signing_key)
    monkeypatch.setattr(google, "_keys", keys)


def token(key: Any = KEY, **override: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "1234",
        "email": "Ada@Gmail.com",
        "email_verified": True,
        "name": "Ada",
        "iat": now,
        "exp": now + 600,
        **override,
    }
    present = {name: value for name, value in claims.items() if value is not None}
    return jwt.encode(present, key, algorithm="RS256")


def test_a_good_token_gives_the_address_lowercased() -> None:
    identity = google._verify(token(), CLIENT_ID)
    assert (identity.sub, identity.email, identity.name, identity.google_owns_address) == (
        "1234",
        "ada@gmail.com",
        "Ada",
        True,
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"aud": "someone-elses-client"},  # minted for another site
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 60},
        {"email_verified": False},
        {"email_verified": None},
        {"email": None},
        {"sub": None},
    ],
)
def test_bad_claims_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(AuthError):
        google._verify(token(**bad), CLIENT_ID)


def test_a_token_signed_by_anyone_else_is_refused() -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(AuthError):
        google._verify(token(key=other), CLIENT_ID)


def test_an_unsigned_token_is_refused() -> None:
    unsigned = jwt.encode({"aud": CLIENT_ID, "email": "a@gmail.com"}, None, algorithm="none")
    with pytest.raises(AuthError):
        google._verify(unsigned, CLIENT_ID)


@pytest.mark.parametrize(
    ("email", "hd", "owns"),
    [
        ("ada@gmail.com", None, True),
        ("ada@company.com", "company.com", True),  # Workspace
        ("ada@company.com", None, False),  # a once-verified outside address
    ],
)
def test_only_addresses_google_runs_may_link(email: str, hd: str | None, owns: bool) -> None:
    identity = google._verify(token(email=email, hd=hd), CLIENT_ID)
    assert identity.google_owns_address is owns
