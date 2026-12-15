import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from icloud_uploader.config import Config
from icloud_uploader.icloud import NeedsLogin, seed_trust_token
from icloud_uploader.service import Uploader
from icloud_uploader.store import Store

LIB = "library-1"


def when(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def asset(i, *, library=None, taken="2026-12-12T10:00:00Z", created="2026-12-12T11:00:00Z",
          size=None, kind="IMAGE", visibility="timeline", trashed=False):
    # Immich checksums library files by path, so the two copies never share one.
    return {"id": f"a{i}", "libraryId": library, "fileCreatedAt": taken, "createdAt": created,
            "checksum": f"sum{i}", "originalFileName": f"PXL_{i}.jpg", "type": kind,
            "exifInfo": {"fileSizeInByte": size or 1000 + i},
            "visibility": visibility, "isTrashed": trashed}


def icloud_copy(i, of, **kw):
    """iCloud's copy, synced back into the library, of phone backup ``of``."""
    return asset(i, library=LIB, size=1000 + of, **kw)


class FakeImmich:
    def __init__(self, assets):
        self.assets = assets
        self.archived = []
        self.since = []

    def created_since(self, since):
        self.since.append(since)
        return [a for a in self.assets if datetime.fromisoformat(a["createdAt"].replace("Z", "+00:00")) > since]

    def asset(self, asset_id):
        return next(a for a in self.assets if a["id"] == asset_id)

    def taken_between(self, start, end):
        return [a for a in self.assets if start <= when(a["fileCreatedAt"]) <= end]

    def download(self, asset_id, dest):
        with open(dest, "w") as f:
            f.write(asset_id)

    def archive(self, ids):
        self.archived += ids

    def scan_libraries(self):
        self.scans = getattr(self, "scans", 0) + 1
        return 1


class FakeICloud:
    def __init__(self):
        self.api = object()
        self.sent = []
        self.fail = {}

    def redact(self, text):
        return text

    def upload(self, path):
        name = os.path.basename(path)
        if name in self.fail:
            raise self.fail[name]
        self.sent.append(name)
        return f"icloud-{name}", False

    def libraries(self):
        if isinstance(self.fail.get("libraries"), Exception):
            raise self.fail["libraries"]
        return {"root": type("Library", (), {"all": []})()}

    def fetch(self, url, path):
        raise AssertionError("nothing to fetch")


class UploaderTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.config = Config(
            immich_url="http://immich", immich_api_key="k", apple_id="", apple_password="",
            state_dir=self.dir.name, upload_since=datetime(2026, 12, 12, tzinfo=timezone.utc),
            poll_seconds=1, dedupe=True, shared_trust_token_file=None, max_attempts=2,
        )
        self.store = Store(os.path.join(self.dir.name, "db"))

    def tearDown(self):
        self.dir.cleanup()

    def make(self, assets):
        self.immich, self.icloud = FakeImmich(assets), FakeICloud()
        return Uploader(self.config, self.immich, self.icloud, self.store)

    def test_sends_only_phone_backups_taken_since_the_start_date(self):
        u = self.make([
            asset(1),                                   # phone, new: send
            asset(2, taken="2026-11-01T00:00:00Z"),     # phone, before the start date
            asset(3, library=LIB),                      # iCloud library file
            asset(4, visibility="hidden"),              # motion-photo video part
            asset(5, trashed=True),
        ])
        u.cycle()
        self.assertEqual(self.icloud.sent, ["PXL_1.jpg"])

    def test_sends_each_photo_once(self):
        u = self.make([asset(1)])
        u.cycle()
        u.cycle()
        self.assertEqual(self.icloud.sent, ["PXL_1.jpg"])
        self.assertEqual(self.store.counts()["uploaded"], 1)

    def test_later_scans_only_ask_for_newer_backups_with_overlap(self):
        u = self.make([asset(1, created="2026-12-12T11:00:00Z")])
        u.cycle()
        u.cycle()
        self.assertEqual(self.immich.since[-1], datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc))

    def test_archives_icloud_copy_once_it_is_in_immich(self):
        u = self.make([asset(1)])
        u.cycle()
        self.assertEqual(self.immich.archived, [])          # iCloud copy not synced back yet
        self.immich.assets.append(icloud_copy(9, of=1))
        self.store.db.execute("UPDATE asset SET checked_at = 0")
        u.cycle()
        self.assertEqual(self.immich.archived, ["a9"])     # the phone copy stays
        u.cycle()
        self.assertEqual(self.immich.archived, ["a9"])     # once

    def test_icloud_copy_matches_by_type_size_and_time_taken(self):
        u = self.make([
            asset(1),
            asset(7, library=LIB, size=999),                                      # other size
            icloud_copy(8, of=1, kind="VIDEO"),                                   # other type
            icloud_copy(9, of=1, taken="2026-12-12T11:00:00Z"),                   # taken an hour apart
            icloud_copy(10, of=1, taken="2026-12-12T10:00:30Z"),                  # the copy
        ])
        u.cycle()
        self.assertEqual(self.icloud.sent, [])
        self.assertEqual(self.immich.archived, ["a10"])

    def test_skips_upload_when_icloud_already_has_the_file(self):
        u = self.make([asset(1), icloud_copy(9, of=1)])
        u.cycle()
        self.assertEqual(self.icloud.sent, [])
        self.assertEqual(self.immich.archived, ["a9"])

    def test_dedupe_off_never_archives(self):
        self.config = Config(**{**self.config.__dict__, "dedupe": False})
        u = self.make([asset(1), icloud_copy(9, of=1)])
        u.cycle()
        self.assertEqual(self.immich.archived, [])

    def test_failures_retry_then_give_up_without_blocking_others(self):
        u = self.make([asset(1), asset(2)])
        self.icloud.fail["PXL_1.jpg"] = RuntimeError("boom")
        u.cycle()
        self.assertEqual(self.icloud.sent, ["PXL_2.jpg"])
        self.store.db.execute("UPDATE asset SET next_try = 0")
        u.cycle()
        self.assertEqual(self.store.counts().get("failed"), 1)
        self.assertEqual(os.listdir(u.tmp), [])          # no downloads left behind

    def test_auth_errors_force_a_new_sign_in(self):
        u = self.make([asset(1)])
        self.icloud.fail["PXL_1.jpg"] = RuntimeError("HTTP 421 Misdirected")
        u.cycle()
        self.assertIsNone(self.icloud.api)

    def test_needs_login_stops_the_cycle(self):
        u = self.make([asset(1)])
        self.icloud.fail["PXL_1.jpg"] = NeedsLogin("2FA")
        with self.assertRaises(NeedsLogin):
            u.cycle()
        self.assertEqual(self.store.counts().get("pending"), 1)  # still queued

    def test_without_upload_since_starts_from_first_run(self):
        self.config = Config(**{**self.config.__dict__, "upload_since": None})
        u = self.make([asset(1, taken="2020-01-01T00:00:00Z", created="2030-01-01T00:00:00Z")])
        u.cycle()
        self.assertEqual(self.icloud.sent, [])
        self.assertIsNotNone(self.store.setting("first_run"))


class TrustTokenTest(unittest.TestCase):
    def test_seeds_and_updates_pyicloud_session(self):
        with tempfile.TemporaryDirectory() as d:
            icps = os.path.join(d, "icps.json")
            with open(icps, "w") as f:
                json.dump({"trustToken": "T1"}, f)
            self.assertTrue(seed_trust_token(d, "me@example.com", icps))
            self.assertFalse(seed_trust_token(d, "me@example.com", icps))
            path = os.path.join(d, "session", "meexamplecom.session")
            with open(path) as f:
                self.assertEqual(json.load(f)["trust_token"], "T1")
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)



class DownloadHookTest(UploaderTest):
    def make_downloading(self, **kw):
        from dataclasses import replace
        self.config = replace(self.config, download_dir=os.path.join(self.dir.name, "lib"), **kw)
        return self.make([])

    def test_download_runs_on_its_schedule_only(self):
        u = self.make_downloading(download_minutes=60)
        calls = []
        u.downloader.run = lambda libs: calls.append(libs) or __import__("icloud_uploader.downloader", fromlist=["Result"]).Result()
        u.cycle()
        u.cycle()
        self.assertEqual(len(calls), 1)

    def test_download_failure_does_not_stop_uploads(self):
        u = self.make_downloading()
        self.icloud.fail["libraries"] = RuntimeError("Apple said no")
        self.immich.assets.append(asset(1))
        with self.assertLogs("icloud_uploader.service", "ERROR"):
            u.cycle()
        self.assertEqual(self.icloud.sent, ["PXL_1.jpg"])

    def test_no_download_dir_means_no_downloads(self):
        u = self.make([])
        self.assertIsNone(u.downloader)
        self.assertEqual(u.download(), 0)


if __name__ == "__main__":
    unittest.main()
