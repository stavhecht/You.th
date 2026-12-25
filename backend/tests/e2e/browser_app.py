"""The API the browser tests run: the real app, with a stand-in for Google.

The credential is taken as the address it proves, so no test needs Google or a
key of its. Which real tokens are trusted is `tests/unit/test_google_signin.py`.
"""

from __future__ import annotations

import app.api.public.readers as readers_api
from app.main import create_app
from app.security.google import GoogleIdentity


async def _verify(credential: str, client_id: str) -> GoogleIdentity:
    return GoogleIdentity(f"sub-{credential}", credential, "Ada", None)


readers_api.verify_google_token = _verify
app = create_app()
