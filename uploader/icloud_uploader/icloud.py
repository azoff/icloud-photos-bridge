"""iCloud Photos through pyicloud: sign-in, 2FA, upload."""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Callable

log = logging.getLogger(__name__)


class NeedsLogin(Exception):
    """Apple wants a 2FA code: run the `login` command."""


def _session_file(state_dir: str, apple_id: str) -> str:
    # pyicloud's own naming: the Apple ID's word characters + ".session"
    return os.path.join(state_dir, "session", "".join(c for c in apple_id if re.match(r"\w", c)) + ".session")


def seed_trust_token(state_dir: str, apple_id: str, icps_state_file: str) -> bool:
    """Put icloud-photos-sync's trust token into pyicloud's session data.

    Returns True when the session file changed.
    """
    with open(icps_state_file, encoding="utf-8") as f:
        token = json.load(f).get("trustToken")
    if not token:
        return False
    path = _session_file(state_dir, apple_id)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    data: dict = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            try:
                data = json.load(f)
            except ValueError:
                data = {}
    if data.get("trust_token") == token:
        return False
    data["trust_token"] = token
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return True


class ICloud:
    def __init__(self, apple_id: str, password: str, state_dir: str, shared_trust_token_file: str | None = None):
        self.apple_id = apple_id
        self.password = password
        self.state_dir = state_dir
        self.shared_trust_token_file = shared_trust_token_file
        self.api = None

    def redact(self, text: str) -> str:
        return text.replace(self.apple_id, "<apple-id>")

    def connect(self, ask_code: Callable[[], str] | None = None):
        """Sign in. Without ``ask_code``, a 2FA demand raises NeedsLogin."""
        from pyicloud import PyiCloudService  # heavy import, kept out of tests

        if self.shared_trust_token_file and seed_trust_token(
            self.state_dir, self.apple_id, self.shared_trust_token_file
        ):
            log.info("using icloud-photos-sync's trust token")
        cookie_dir = os.path.join(self.state_dir, "session")
        os.makedirs(cookie_dir, mode=0o700, exist_ok=True)
        api = PyiCloudService(self.apple_id, self.password, cookie_directory=cookie_dir, with_family=False)
        if api.requires_2fa:
            if ask_code is None:
                raise NeedsLogin("Apple asks for a 2FA code")
            if not api.validate_2fa_code(ask_code().strip()):
                raise NeedsLogin("Apple refused the 2FA code")
            if not api.trust_session():
                log.warning("Apple didn't trust the session; the next sign-in will ask for a code again")
        self.api = api
        return api

    def libraries(self) -> dict:
        if self.api is None:
            self.connect()
        return self.api.photos.libraries

    def fetch(self, url: str, path: str) -> None:
        """Stream one iCloud download link to a file."""
        if self.api is None:
            self.connect()
        with self.api.session.get(url, stream=True, timeout=(30, 300)) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)

    def upload(self, path: str) -> tuple[str | None, bool]:
        """Upload one file into the main library: (iCloud record id, already there)."""
        if self.api is None:
            self.connect()
        asset = self.api.photos.upload(path)
        if asset is None:
            raise RuntimeError("iCloud returned no asset for the upload")
        duplicate = bool(getattr(asset, "is_duplicate", False))
        return getattr(asset, "id", None), duplicate
