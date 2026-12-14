"""What has been sent to iCloud, in SQLite under the state directory."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass

SCHEMA = """
CREATE TABLE IF NOT EXISTS asset (
  immich_id     TEXT PRIMARY KEY,
  checksum      TEXT NOT NULL,
  file_name     TEXT NOT NULL,
  -- pending | uploaded | failed
  status        TEXT NOT NULL,
  attempts      INTEGER NOT NULL DEFAULT 0,
  next_try      REAL NOT NULL DEFAULT 0,
  last_error    TEXT,
  icloud_id     TEXT,
  duplicate     INTEGER NOT NULL DEFAULT 0,
  uploaded_at   REAL,
  -- set once iCloud's copy is in Immich and archived, leaving the phone copy
  archived_at   REAL,
  checked_at    REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@dataclass
class Row:
    immich_id: str
    checksum: str
    file_name: str
    status: str
    attempts: int


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def setting(self, key: str, default: str | None = None) -> str | None:
        row = self.db.execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO setting(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def known(self, immich_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM asset WHERE immich_id = ?", (immich_id,)).fetchone() is not None

    def add(self, immich_id: str, checksum: str, file_name: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO asset(immich_id, checksum, file_name, status) VALUES (?, ?, ?, 'pending')",
                (immich_id, checksum, file_name),
            )

    def due(self, now: float | None = None, limit: int = 50) -> list[Row]:
        now = time.time() if now is None else now
        rows = self.db.execute(
            "SELECT immich_id, checksum, file_name, status, attempts FROM asset "
            "WHERE status = 'pending' AND next_try <= ? ORDER BY rowid LIMIT ?",
            (now, limit),
        ).fetchall()
        return [Row(*r) for r in rows]

    def uploaded(self, immich_id: str, icloud_id: str | None, duplicate: bool) -> None:
        with self.db:
            self.db.execute(
                "UPDATE asset SET status = 'uploaded', icloud_id = ?, duplicate = ?, uploaded_at = ?, "
                "last_error = NULL WHERE immich_id = ?",
                (icloud_id, int(duplicate), time.time(), immich_id),
            )

    def failed_attempt(self, immich_id: str, error: str, max_attempts: int) -> int:
        """Record a failure; retry later with backoff, or give up. Returns attempts so far."""
        attempts = self.db.execute("SELECT attempts FROM asset WHERE immich_id = ?", (immich_id,)).fetchone()[0] + 1
        status = "failed" if attempts >= max_attempts else "pending"
        backoff = min(6 * 3600, 60 * 2 ** attempts)
        with self.db:
            self.db.execute(
                "UPDATE asset SET attempts = ?, status = ?, last_error = ?, next_try = ? WHERE immich_id = ?",
                (attempts, status, error[:500], time.time() + backoff, immich_id),
            )
        return attempts

    def to_dedupe(self, older_than: float, limit: int = 200) -> list[Row]:
        rows = self.db.execute(
            "SELECT immich_id, checksum, file_name, status, attempts FROM asset "
            "WHERE status = 'uploaded' AND archived_at IS NULL AND checked_at <= ? "
            "ORDER BY checked_at LIMIT ?",
            (older_than, limit),
        ).fetchall()
        return [Row(*r) for r in rows]

    def checked(self, immich_id: str) -> None:
        with self.db:
            self.db.execute("UPDATE asset SET checked_at = ? WHERE immich_id = ?", (time.time(), immich_id))

    def archived(self, immich_id: str) -> None:
        with self.db:
            self.db.execute("UPDATE asset SET archived_at = ? WHERE immich_id = ?", (time.time(), immich_id))

    def counts(self) -> dict[str, int]:
        out = dict(self.db.execute("SELECT status, COUNT(*) FROM asset GROUP BY status").fetchall())
        out["archived"] = self.db.execute("SELECT COUNT(*) FROM asset WHERE archived_at IS NOT NULL").fetchone()[0]
        return out
