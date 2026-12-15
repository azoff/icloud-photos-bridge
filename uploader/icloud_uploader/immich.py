"""The few Immich API calls the uploader needs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterator

import requests


class Immich:
    def __init__(self, url: str, api_key: str, session: requests.Session | None = None):
        self.url = url.rstrip("/") + "/api"
        self.http = session or requests.Session()
        self.http.headers["x-api-key"] = api_key

    def _search(self, body: dict[str, Any]) -> dict[str, Any]:
        r = self.http.post(f"{self.url}/search/metadata", json=body, timeout=60)
        r.raise_for_status()
        return r.json()["assets"]

    def created_since(self, since: datetime, page_size: int = 500) -> Iterator[dict[str, Any]]:
        """Every timeline asset added to Immich since ``since``, oldest first.

        Immich ignores search fields it doesn't know (a ``libraryId: null``
        filter included), so callers tell phone uploads from library files by
        ``libraryId`` themselves.
        """
        page: int | None = 1
        while page:
            data = self._search(
                {
                    "createdAfter": since.isoformat(),
                    "visibility": "timeline",
                    "withDeleted": False,
                    "order": "asc",
                    "size": page_size,
                    "page": page,
                }
            )
            yield from data["items"]
            nxt = data.get("nextPage")
            page = int(nxt) if nxt else None

    def asset(self, asset_id: str) -> dict[str, Any]:
        r = self.http.get(f"{self.url}/assets/{asset_id}", timeout=60)
        r.raise_for_status()
        return r.json()

    def taken_between(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        body = {"takenAfter": start.isoformat(), "takenBefore": end.isoformat(), "withExif": True, "withDeleted": False, "size": 200}
        return self._search(body)["items"]

    def download(self, asset_id: str, dest: str) -> None:
        with self.http.get(f"{self.url}/assets/{asset_id}/original", stream=True, timeout=(10, 600)) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)

    def archive(self, asset_ids: list[str]) -> None:
        r = self.http.put(f"{self.url}/assets", json={"ids": asset_ids, "visibility": "archive"}, timeout=60)
        r.raise_for_status()

    def scan_libraries(self) -> int:
        """Ask Immich to rescan its external libraries; returns how many."""
        r = self.http.get(f"{self.url}/libraries", timeout=60)
        r.raise_for_status()
        ids = [lib["id"] for lib in r.json()]
        for library_id in ids:
            self.http.post(f"{self.url}/libraries/{library_id}/scan", timeout=60).raise_for_status()
        return len(ids)
