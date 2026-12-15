"""iCloud Photos -> a local folder Immich reads, on the uploader's Apple session.

The layout is icloud-photos-sync's, so a library it built carries straight on:
originals and edits in _All-Photos (shared library: _Shared-Photos), named by
Apple's checksum (base64url) plus a type extension, timed to the record's
modification time. Files already present with the right size are left alone.
"""

from __future__ import annotations

import base64
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Iterable

log = logging.getLogger(__name__)

PRIMARY_DIR = "_All-Photos"
SHARED_DIR = "_Shared-Photos"

# icloud-photos-sync's type table (photos-library/model/file-type.ts)
EXT = {
    "public.png": "png", "public.mpeg-4": "mp4", "public.jpeg": "jpeg", "public.jpeg-xl": "jxl",
    "com.apple.quicktime-movie": "mov", "public.heic": "heic", "public.image": "HEIC",
    "com.sony.arw-raw-image": "arw", "org.webmproject.webp": "webp", "com.compuserve.gif": "gif",
    "com.adobe.raw-image": "dng", "public.tiff": "tiff", "public.jpeg-2000": "jp2",
    "com.truevision.tga-image": "tga", "com.sgi.sgi-image": "sgi", "com.adobe.photoshop-image": "psd",
    "public.pbm": "pbm", "public.heif": "heif", "com.microsoft.bmp": "bmp", "public.mpeg": "mpg",
    "com.apple.m4v-video": "m4v", "public.3gpp": "3gp", "public.mpeg-2-video": "m2v",
    "com.fuji.raw-image": "raf", "com.canon.cr2-raw-image": "cr2", "com.panasonic.rw2-raw-image": "rw2",
    "com.nikon.nrw-raw-image": "nrw", "com.pentax.raw-image": "pef", "com.nikon.raw-image": "nef",
    "com.olympus.raw-image": "orf", "public.avi": "avi", "com.adobe.pdf": "pdf",
    "public.avchd-mpeg-2-transport-stream": "mts", "com.adobe.illustrator.ai-image": "ai",
    "com.canon.cr3-raw-image": "cr3", "com.olympus.or-raw-image": "orf", "public.item": "largeThumbnail",
    "public.mpo-image": "mpo", "com.dji.mimo.pano.jpeg": "jpg", "public.avif": "avif",
    "com.apple.m4a-audio": "m4a", "com.canon.crw-raw-image": "crw", "public.mp3": "mp3",
    "com.microsoft.waveform-audio": "wav",
}

# More local files than this missing from iCloud looks like a bad listing, not deletions.
DELETE_LIMIT = 25
DELETE_FRACTION = 0.01


@dataclass(frozen=True)
class Wanted:
    name: str
    url: str | None
    size: int | None
    modified_ms: int


@dataclass
class Result:
    listed: int = 0
    downloaded: int = 0
    deleted: int = 0
    skipped_types: set[str] = field(default_factory=set)
    held_back: dict[str, int] = field(default_factory=dict)  # dir -> deletions not made

    @property
    def changed(self) -> bool:
        return bool(self.downloaded or self.deleted)


def file_name(checksum: str, descriptor: str | None) -> str | None:
    ext = EXT.get(descriptor or "")
    if not checksum or not ext:
        return None
    raw = base64.b64decode(checksum + "=" * (-len(checksum) % 4))
    return base64.urlsafe_b64encode(raw).decode().rstrip("=") + "." + ext


def _field(record: Any, name: str) -> Any:
    if isinstance(record, dict):
        value = (record.get("fields") or {}).get(name)
        return value.get("value") if isinstance(value, dict) and "value" in value else value
    value = record.fields.get_value(name)
    return value.get("value") if isinstance(value, dict) and "value" in value else value


def _token(value: Any) -> tuple[str | None, int | None, str | None]:
    if value is None:
        return None, None, None
    if isinstance(value, dict):
        return value.get("fileChecksum"), value.get("size"), value.get("downloadURL")
    return getattr(value, "fileChecksum", None), getattr(value, "size", None), getattr(value, "downloadURL", None)


def _modified_ms(record: Any) -> int:
    stamp = (record.get("modified") or {}).get("timestamp") if isinstance(record, dict) else getattr(getattr(record, "modified", None), "timestamp", None)
    if isinstance(stamp, datetime):
        return round(stamp.timestamp() * 1000)
    return int(stamp or 0)


def wanted_files(master: Any, asset: Any, skipped: set[str] | None = None) -> list[Wanted]:
    """The files icloud-photos-sync keeps for one photo: the original, plus the edit if any."""
    out = []
    pairs = [(master, "resOriginalRes", "resOriginalFileType")]
    if _field(asset, "adjustmentType"):
        if _field(asset, "resJPEGFullRes") is not None:
            pairs.append((asset, "resJPEGFullRes", "resJPEGFullFileType"))
        elif _field(asset, "resVidFullRes") is not None:
            pairs.append((asset, "resVidFullRes", "resVidFullFileType"))
    for record, res, kind in pairs:
        checksum, size, url = _token(_field(record, res))
        descriptor = _field(record, kind)
        name = file_name(checksum, descriptor) if checksum else None
        if name is None:
            if checksum and skipped is not None:
                skipped.add(str(descriptor))
            continue
        out.append(Wanted(name, url, size, _modified_ms(record)))
    return out


def library_dirs(libraries: dict[str, Any]) -> Iterable[tuple[str, Any]]:
    for key, library in libraries.items():
        if key == "root":
            yield PRIMARY_DIR, library
        elif key.startswith("shared:SharedSync-"):
            yield SHARED_DIR, library


class Downloader:
    def __init__(self, root: str, fetch: Callable[[str, str], None], dry_run: bool = False):
        self.root = root
        self.fetch = fetch  # (url, path): write the url's bytes to path
        self.dry_run = dry_run

    def local_files(self, folder: str) -> dict[str, int]:
        path = os.path.join(self.root, folder)
        try:
            entries = os.scandir(path)
        except FileNotFoundError:
            return {}
        with entries:
            return {e.name: e.stat().st_size for e in entries if not e.name.startswith(".") and e.is_file(follow_symlinks=False)}

    def run(self, libraries: dict[str, Any]) -> Result:
        """Bring each folder in line with its iCloud library; deletions only after a full listing."""
        result = Result()
        wanted: dict[str, dict[str, Wanted]] = {}
        for folder, library in library_dirs(libraries):
            files = wanted.setdefault(folder, {})
            local = self.local_files(folder)
            os.makedirs(os.path.join(self.root, folder), exist_ok=True)
            for photo in library.all:
                result.listed += 1
                for w in wanted_files(photo.master_record, photo.asset_record, result.skipped_types):
                    files[w.name] = w
                    if local.get(w.name) == w.size and w.size is not None:
                        continue
                    if self.save(folder, w):
                        result.downloaded += 1
        for folder, files in wanted.items():
            local = self.local_files(folder)
            gone = sorted(set(local) - set(files))
            if not gone:
                continue
            if len(gone) > max(DELETE_LIMIT, DELETE_FRACTION * len(local)):
                result.held_back[folder] = len(gone)
                continue
            for name in gone:
                if not self.dry_run:
                    os.remove(os.path.join(self.root, folder, name))
                result.deleted += 1
                log.info("%s/%s: gone from iCloud%s", folder, name, " (dry run)" if self.dry_run else "; removed")
        return result

    def save(self, folder: str, w: Wanted) -> bool:
        if self.dry_run:
            log.info("%s/%s: would download (dry run)", folder, w.name)
            return True
        if not w.url:
            log.warning("%s/%s: iCloud gave no download link", folder, w.name)
            return False
        final = os.path.join(self.root, folder, w.name)
        part = os.path.join(self.root, folder, f".{w.name}.part")  # dotfiles: Immich skips them
        try:
            self.fetch(w.url, part)
            size = os.path.getsize(part)
            if w.size is not None and size != w.size:
                raise IOError(f"got {size} bytes, iCloud said {w.size}")
            seconds = w.modified_ms / 1000
            os.utime(part, (seconds, seconds))
            os.replace(part, final)
        except Exception as e:  # noqa: BLE001 - one bad file mustn't stop the rest
            log.warning("%s/%s: download failed: %s", folder, w.name, e)
            if os.path.exists(part):
                os.remove(part)
            return False
        log.info("%s/%s: downloaded", folder, w.name)
        return True


def summary(result: Result) -> str:
    return f"{result.listed} photos listed, {result.downloaded} downloaded, {result.deleted} removed"


def held_back_message(result: Result) -> str | None:
    if not result.held_back:
        return None
    parts = ", ".join(f"{n} in {d}" for d, n in result.held_back.items())
    return f"iCloud no longer lists {parts}; that's more than looks safe to delete, so they're kept. Check iCloud, then remove them by hand if it's right."

