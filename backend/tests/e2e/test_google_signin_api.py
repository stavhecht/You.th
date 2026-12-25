"""Sign in with Google over HTTP: create, link, refuse. The token check is stubbed
here; `tests/unit/test_google_signin.py` covers which tokens are trusted."""

from __future__ import annotations

from typing import Any

import pytest

import app.api.public.readers as readers_api
from app.config import get_settings
from app.security.auth import AuthError
from app.security.google import GoogleIdentity, GoogleUnavailable

PASSWORD = "Reader-password-1"


@pytest.fixture
def google(client: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Switch Google sign-in on; the test sets what the next token proves."""
    configured = get_settings().model_copy(update={"google_client_id": "test-client"})
    client.app.dependency_overrides[get_settings] = lambda: configured
    proves: dict[str, Any] = {}

    async def verify(credential: str, client_id: str) -> GoogleIdentity:
        assert client_id == "test-client"
        if "error" in proves:
            raise proves["error"]
        return GoogleIdentity(
            proves.get("sub", "sub-" + proves["email"]),
            proves["email"],
            proves.get("name"),
            proves.get("hd"),
        )

    monkeypatch.setattr(readers_api, "verify_google_token", verify)
    return proves


def _google(client: Any) -> Any:
    return client.post("/api/readers/google", json={"credential": "x"})


def _me(client: Any, response: Any) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    auth = {"Authorization": f"Bearer {response.json()['access_token']}"}
    me = client.get("/api/readers/me", headers=auth)
    assert me.status_code == 200
    return me.json()  # type: ignore[no-any-return]


def _signup(client: Any, email: str) -> str:
    response = client.post(
        "/api/readers/signup",
        json={"email": email, "password": PASSWORD, "displayName": "R"},
    )
    assert response.status_code == 201, response.text
    me = client.get(
        "/api/readers/me",
        headers={"Authorization": f"Bearer {response.json()['access_token']}"},
    )
    return str(me.json()["id"])


def test_switched_off_without_a_client_id(client: Any) -> None:
    assert client.get("/api/readers/google").json() == {"clientId": None}
    assert _google(client).status_code == 404


def test_the_client_id_is_published_when_set(client: Any, google: dict[str, Any]) -> None:
    assert client.get("/api/readers/google").json() == {"clientId": "test-client"}


def test_a_new_address_gets_a_confirmed_account(client: Any, google: dict[str, Any]) -> None:
    google.update(email="new@gmail.com", name="New Reader")
    me = _me(client, _google(client))
    assert (me["email"], me["displayName"], me["emailVerified"]) == (
        "new@gmail.com",
        "New Reader",
        True,
    )
    assert me["onboardingRequired"] is True
    # And the same Google account signs into the same reader next time.
    assert _me(client, _google(client))["id"] == me["id"]


def test_a_gmail_address_links_to_its_account(client: Any, google: dict[str, Any]) -> None:
    reader_id = _signup(client, "ada@gmail.com")
    google.update(email="ada@gmail.com")
    me = _me(client, _google(client))
    assert me["id"] == reader_id
    assert me["emailVerified"] is True
    # The password still works.
    login = client.post(
        "/api/readers/login", json={"email": "ada@gmail.com", "password": PASSWORD}
    )
    assert login.status_code == 200


def test_a_workspace_address_links(client: Any, google: dict[str, Any]) -> None:
    reader_id = _signup(client, "ada@company.test")
    google.update(email="ada@company.test", hd="company.test")
    assert _me(client, _google(client))["id"] == reader_id


def test_an_outside_address_is_not_linked(client: Any, google: dict[str, Any]) -> None:
    _signup(client, "ada@outside.test")
    google.update(email="ada@outside.test")
    response = _google(client)
    assert response.status_code == 409
    assert "Sign in with your password" in response.json()["detail"]


def test_an_outside_address_google_created_signs_in_again(
    client: Any, google: dict[str, Any]
) -> None:
    """Matched by Google's id, so the no-linking rule for outside addresses
    never turns away the account Google itself created."""
    google.update(email="new@outside.test")
    first = _me(client, _google(client))
    assert _me(client, _google(client))["id"] == first["id"]


def test_a_second_google_account_cannot_take_a_linked_address(
    client: Any, google: dict[str, Any]
) -> None:
    google.update(email="ada@gmail.com", sub="first-google-account")
    _me(client, _google(client))
    google.update(sub="another-google-account")
    assert _google(client).status_code == 409


def test_a_bad_token_is_401_and_an_outage_is_503(client: Any, google: dict[str, Any]) -> None:
    google["error"] = AuthError("bad")
    assert _google(client).status_code == 401
    google["error"] = GoogleUnavailable("down")
    assert _google(client).status_code == 503
