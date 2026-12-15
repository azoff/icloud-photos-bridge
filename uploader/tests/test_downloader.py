import base64
import os
import tempfile
import unittest

from icloud_uploader import downloader
from icloud_uploader.downloader import Downloader, file_name, held_back_message


def checksum(i):
    # 21 bytes, like Apple's; byte 0xfb makes '+' and '/' in standard base64
    return base64.b64encode(bytes([1, 0xFB, 0xFF]) + i.to_bytes(18, "big")).decode()


def master(i, size=100, kind="public.heic", modified=1_700_000_000_123):
    return {"recordName": f"m{i}", "modified": {"timestamp": modified}, "fields": {
        "resOriginalRes": {"value": {"fileChecksum": checksum(i), "size": size, "downloadURL": f"https://x/{i}"}},
        "resOriginalFileType": {"value": kind}}}


def asset(i, edit=None):
    fields = {}
    if edit:
        fields = {"adjustmentType": {"value": "com.apple.photo"},
                  "resJPEGFullRes": {"value": {"fileChecksum": checksum(edit), "size": 50, "downloadURL": f"https://x/{edit}"}},
                  "resJPEGFullFileType": {"value": "public.jpeg"}}
    return {"recordName": f"a{i}", "modified": {"timestamp": 1_700_000_500_000}, "fields": fields}


class Photo:
    def __init__(self, m, a):
        self.master_record, self.asset_record = m, a


class Library:
    def __init__(self, photos):
        self.all = photos


def name(i, ext="heic"):
    return file_name(checksum(i), {"heic": "public.heic", "jpeg": "public.jpeg"}[ext])


class FileNameTest(unittest.TestCase):
    def test_matches_icloud_photos_sync(self):
        # A real file name from a library icloud-photos-sync built
        self.assertEqual(file_name("Aa01OWFiK3TeavQXlYxC9qHWvBeD", "public.png"), "Aa01OWFiK3TeavQXlYxC9qHWvBeD.png")
        self.assertEqual(file_name("+/8=", "public.image"), "-_8.HEIC")
        self.assertIsNone(file_name("AAAA", "com.example.unknown"))


class DownloaderTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.fetched = []
        os.makedirs(os.path.join(self.root, "_All-Photos"))

    def fetch(self, url, path):
        self.fetched.append(url)
        size = 50 if url in ("https://x/90", "https://x/91") else 100
        with open(path, "wb") as f:
            f.write(b"x" * size)

    def put(self, folder, file, size=100):
        with open(os.path.join(self.root, folder, file), "wb") as f:
            f.write(b"x" * size)

    def files(self, folder="_All-Photos"):
        return sorted(os.listdir(os.path.join(self.root, folder)))

    def test_downloads_only_whats_missing_and_keeps_icloud_times(self):
        self.put("_All-Photos", name(1))
        result = Downloader(self.root, self.fetch).run({"root": Library([Photo(master(1), asset(1)), Photo(master(2), asset(2))])})
        self.assertEqual(self.fetched, ["https://x/2"])
        self.assertEqual((result.listed, result.downloaded, result.deleted), (2, 1, 0))
        self.assertEqual(self.files(), sorted([name(1), name(2)]))
        self.assertAlmostEqual(os.path.getmtime(os.path.join(self.root, "_All-Photos", name(2))), 1_700_000_000.123, places=2)

    def test_edits_are_kept_beside_originals(self):
        Downloader(self.root, self.fetch).run({"root": Library([Photo(master(1), asset(1, edit=90))])})
        self.assertEqual(self.files(), sorted([name(1), name(90, "jpeg")]))

    def test_size_mismatch_redownloads_and_bad_download_is_dropped(self):
        self.put("_All-Photos", name(1), size=7)
        Downloader(self.root, self.fetch).run({"root": Library([Photo(master(1), asset(1)), Photo(master(3, size=999), asset(3))])})
        self.assertEqual(self.files(), [name(1)])  # 3 came back short: no file, no leftover .part

    def test_shared_library_goes_to_its_own_folder(self):
        libs = {"root": Library([]), "shared:SharedSync-ABC": Library([Photo(master(4), asset(4))]), "Other": Library([Photo(master(5), asset(5))])}
        Downloader(self.root, self.fetch).run(libs)
        self.assertEqual(self.files("_Shared-Photos"), [name(4)])
        self.assertEqual(self.fetched, ["https://x/4"])

    def test_removes_what_icloud_dropped_but_ignores_hidden_files(self):
        for i in (1, 2):
            self.put("_All-Photos", name(i))
        self.put("_All-Photos", ".something.part")
        result = Downloader(self.root, self.fetch).run({"root": Library([Photo(master(1), asset(1))])})
        self.assertEqual(result.deleted, 1)
        self.assertEqual(self.files(), sorted([".something.part", name(1)]))

    def test_holds_back_mass_deletions(self):
        for i in range(1, 40):
            self.put("_All-Photos", name(i))
        result = Downloader(self.root, self.fetch).run({"root": Library([Photo(master(1), asset(1))])})
        self.assertEqual(result.deleted, 0)
        self.assertEqual(result.held_back, {"_All-Photos": 38})
        self.assertEqual(len(self.files()), 39)
        self.assertIn("38 in _All-Photos", held_back_message(result))

    def test_dry_run_changes_nothing(self):
        self.put("_All-Photos", name(9))
        result = Downloader(self.root, self.fetch, dry_run=True).run({"root": Library([Photo(master(1), asset(1))])})
        self.assertEqual((result.downloaded, result.deleted), (1, 1))
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.files(), [name(9)])

    def test_unknown_types_are_reported_not_fatal(self):
        result = Downloader(self.root, self.fetch).run({"root": Library([Photo(master(1, kind="com.example.new"), asset(1))])})
        self.assertEqual(result.skipped_types, {"com.example.new"})
        self.assertEqual(self.files(), [])


if __name__ == "__main__":
    unittest.main()
