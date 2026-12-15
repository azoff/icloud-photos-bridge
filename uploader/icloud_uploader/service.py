"""Phone backups in Immich → iCloud Photos, then one copy per photo in Immich.

Each cycle:
1. Find photos and videos the Immich app backed up (assets in no library) taken
   on or after the start date, and queue them.
2. Upload what's queued to iCloud. If an Immich library already holds the same
   file, iCloud has it: skip the upload.
3. Once the downloader brings iCloud's copy into an Immich library, archive
   that copy, so each photo shows once: the Immich app always shows the phone's
   own copy, so that is the one to keep. Archiving hides, never deletes.

Every DOWNLOAD_MINUTES it also mirrors iCloud Photos into DOWNLOAD_DIR (see
downloader.py), on the same Apple session, so Apple sees one sign-in.

Immich checksums library files by path, not content, so the two copies are
matched by type, file size and time taken (iCloud returns uploads byte for byte).
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .config import Config
from .downloader import Downloader, held_back_message, summary
from .icloud import ICloud, NeedsLogin
from .immich import Immich
from .store import Store

log = logging.getLogger(__name__)

# iCloud may round the time taken; the file size does the real matching
TAKEN_SLACK = timedelta(minutes=1)

AUTH_ERROR = re.compile(r"2FA|Login|Auth|\b(401|421|450)\b", re.I)


def _when(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def is_phone_upload(asset: dict) -> bool:
    return asset.get("libraryId") is None and not asset.get("isTrashed") and asset.get("visibility", "timeline") == "timeline"


class Uploader:
    def __init__(self, config: Config, immich: Immich, icloud: ICloud, store: Store):
        self.config = config
        self.immich = immich
        self.icloud = icloud
        self.store = store
        self.tmp = os.path.join(config.state_dir, "tmp")
        os.makedirs(self.tmp, exist_ok=True)
        self.downloader = (
            Downloader(config.download_dir, icloud.fetch, dry_run=config.download_dry_run)
            if config.download_dir else None
        )
        self.next_download = 0.0

    # 1. queue ---------------------------------------------------------------

    def start_date(self) -> datetime:
        if self.config.upload_since:
            return self.config.upload_since
        first = self.store.setting("first_run")
        if first is None:
            first = datetime.now(timezone.utc).isoformat()
            self.store.set_setting("first_run", first)
            log.info("UPLOAD_SINCE unset: sending photos taken from now on")
        return _when(first)

    def scan(self) -> int:
        since = self.start_date()
        # Backups added since the last scan, with an hour's overlap; the first
        # scan looks back to the start date.
        mark = self.store.setting("scanned_until")
        added_after = (_when(mark) - timedelta(hours=1)) if mark else since
        newest = mark
        queued = 0
        for asset in self.immich.created_since(added_after):
            created = asset.get("createdAt")
            if created and (newest is None or _when(created) > _when(newest)):
                newest = created
            if not is_phone_upload(asset) or self.store.known(asset["id"]):
                continue
            if _when(asset["fileCreatedAt"]) < since:
                continue
            self.store.add(asset["id"], asset["checksum"], asset["originalFileName"])
            queued += 1
        if newest:
            self.store.set_setting("scanned_until", newest)
        return queued

    # 2. upload --------------------------------------------------------------

    def library_twins(self, asset_id: str) -> list[dict]:
        """iCloud's copies, in an Immich library, of a phone backup."""
        try:
            phone = self.immich.asset(asset_id)
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code in (400, 404):
                return []  # the phone copy is gone
            raise
        size = (phone.get("exifInfo") or {}).get("fileSizeInByte")
        if not size or phone.get("isTrashed"):
            return []
        taken = _when(phone["fileCreatedAt"])
        return [
            a for a in self.immich.taken_between(taken - TAKEN_SLACK, taken + TAKEN_SLACK)
            if a.get("libraryId") and not a.get("isTrashed") and a.get("type") == phone.get("type")
            and (a.get("exifInfo") or {}).get("fileSizeInByte") == size
        ]

    def upload_due(self) -> int:
        done = 0
        for row in self.store.due():
            if self.library_twins(row.immich_id):
                # Already in iCloud (and synced back): nothing to send.
                self.store.uploaded(row.immich_id, None, duplicate=True)
                done += 1
                continue
            path = os.path.join(self.tmp, os.path.basename(row.file_name))
            try:
                self.immich.download(row.immich_id, path)
                icloud_id, duplicate = self.icloud.upload(path)
            except NeedsLogin:
                raise
            except Exception as e:  # noqa: BLE001 - one bad file mustn't stop the rest
                err = self.icloud.redact(f"{type(e).__name__}: {e}")
                if AUTH_ERROR.search(err):
                    self.icloud.api = None  # sign in again next time
                n = self.store.failed_attempt(row.immich_id, err, self.config.max_attempts)
                log.warning("%s: upload failed (attempt %d/%d): %s", row.file_name, n, self.config.max_attempts, err)
                continue
            finally:
                if os.path.exists(path):
                    os.remove(path)
            self.store.uploaded(row.immich_id, icloud_id, duplicate)
            log.info("%s: %s", row.file_name, "already in iCloud" if duplicate else "uploaded to iCloud")
            done += 1
        return done

    # 3. one copy per photo --------------------------------------------------

    def dedupe(self) -> int:
        if not self.config.dedupe:
            return 0
        archived = 0
        # Recheck each phone copy at most every half hour.
        for row in self.store.to_dedupe(older_than=time.time() - 1800):
            twins = [a["id"] for a in self.library_twins(row.immich_id) if a.get("visibility", "timeline") == "timeline"]
            if twins:
                self.immich.archive(twins)
                self.store.archived(row.immich_id)
                log.info("%s: iCloud's copy is in Immich; archived it", row.file_name)
                archived += 1
            else:
                self.store.checked(row.immich_id)
        return archived

    # 4. iCloud -> local library ----------------------------------------------

    def download(self) -> int:
        if self.downloader is None or time.time() < self.next_download:
            return 0
        self.next_download = time.time() + self.config.download_minutes * 60
        try:
            result = self.downloader.run(self.icloud.libraries())
        except NeedsLogin:
            raise
        except Exception as e:  # noqa: BLE001 - downloads failing mustn't stop uploads
            err = self.icloud.redact(f"{type(e).__name__}: {e}")
            if AUTH_ERROR.search(err):
                self.icloud.api = None
            log.error("iCloud download failed: %s", err)
            self.next_download = time.time() + 15 * 60
            return 0
        if result.skipped_types:
            log.warning("skipped unknown file types: %s", ", ".join(sorted(result.skipped_types)))
        message = held_back_message(result)
        if message:
            log.error(message)
        if result.changed and not self.downloader.dry_run:
            try:
                self.immich.scan_libraries()
            except requests.RequestException as e:
                log.warning("couldn't ask Immich to rescan its libraries: %s", e)
        if result.changed or self.downloader.dry_run:
            log.info("iCloud download: %s%s", summary(result), " (dry run)" if self.downloader.dry_run else "")
        return result.downloaded

    # ------------------------------------------------------------------------

    def cycle(self) -> dict[str, int]:
        return {"queued": self.scan(), "uploaded": self.upload_due(), "downloaded": self.download(), "archived": self.dedupe()}

    def heartbeat(self) -> None:
        with open(os.path.join(self.config.state_dir, "heartbeat"), "w") as f:
            f.write(str(time.time()))

    def logged_in_at(self) -> float:
        """When the `login` command last succeeded (it touches this file)."""
        try:
            return os.path.getmtime(os.path.join(self.config.state_dir, "login-done"))
        except OSError:
            return 0.0

    def run_forever(self) -> None:
        login_wait_until = 0.0
        while True:
            try:
                if login_wait_until and self.logged_in_at() > login_wait_until - 6 * 3600:
                    log.info("login done; resuming uploads")
                    login_wait_until = 0.0
                    self.icloud.api = None
                if time.time() >= login_wait_until:
                    stats = self.cycle()
                    if any(stats.values()):
                        log.info("cycle: %s; totals: %s", stats, self.store.counts())
                else:
                    # No iCloud until someone runs `login`, but keep the
                    # phone-copy cleanup going.
                    self.scan()
                    self.dedupe()
            except NeedsLogin as e:
                log.error("%s. Run: docker compose run --rm <this service> login", e)
                # Don't sign in again (and send Apple 2FA prompts) for a while.
                login_wait_until = time.time() + 6 * 3600
            except Exception as e:  # noqa: BLE001
                log.exception("cycle failed: %s", self.icloud.redact(str(e)))
            self.heartbeat()
            time.sleep(self.config.poll_seconds)
