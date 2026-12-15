"""Settings, all from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Config:
    immich_url: str
    immich_api_key: str
    apple_id: str
    apple_password: str
    state_dir: str
    # Only photos and videos taken on or after this are sent to iCloud.
    # Unset: those taken on or after the uploader's first run.
    upload_since: datetime | None
    poll_seconds: int
    # Archive iCloud's copy in Immich once it is in an Immich library, so each
    # photo shows once.
    dedupe: bool
    # icloud-photos-sync's state file: when set, its trust token seeds this
    # uploader's sign-in, so one 2FA renewal serves both.
    shared_trust_token_file: str | None
    max_attempts: int
    # Mirror iCloud Photos into this folder (icloud-photos-sync's layout) every
    # download_minutes, on the same Apple session. Unset: no downloads.
    download_dir: str | None = None
    download_minutes: int = 60
    download_dry_run: bool = False

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Config":
        e = os.environ if env is None else env
        return cls(
            immich_url=e.get("IMMICH_URL", "http://immich-server:2283").rstrip("/"),
            immich_api_key=e.get("IMMICH_API_KEY") or _read(e.get("IMMICH_API_KEY_FILE")),
            apple_id=e.get("APPLE_ID_USER") or _read(e.get("APPLE_ID_USER_FILE")),
            apple_password=e.get("APPLE_ID_PWD") or _read(e.get("APPLE_ID_PWD_FILE")),
            state_dir=e.get("STATE_DIR", "/state"),
            upload_since=_date(e.get("UPLOAD_SINCE")),
            poll_seconds=int(e.get("POLL_SECONDS", "300")),
            dedupe=_flag(e.get("DEDUPE"), True),
            shared_trust_token_file=e.get("SHARED_TRUST_TOKEN_FILE") or None,
            max_attempts=int(e.get("MAX_ATTEMPTS", "5")),
            download_dir=e.get("DOWNLOAD_DIR") or None,
            download_minutes=int(e.get("DOWNLOAD_MINUTES", "60")),
            download_dry_run=_flag(e.get("DOWNLOAD_DRY_RUN"), False),
        )


def _flag(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.lower() not in ("0", "false", "no", "off")


def _read(path: str | None) -> str:
    if not path:
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read().strip()
