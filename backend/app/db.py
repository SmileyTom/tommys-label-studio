"""SQLite persistence (stdlib sqlite3, WAL). Small, explicit, no ORM."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS templates (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'Eigene',
        description TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]',
        document TEXT NOT NULL, builtin INTEGER NOT NULL DEFAULT 0, favorite INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL, updated_at REAL NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, request_id TEXT UNIQUE, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        status TEXT NOT NULL, source TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
        document TEXT NOT NULL, rows TEXT NOT NULL DEFAULT '[]', options TEXT NOT NULL DEFAULT '{}',
        template_id TEXT, payload_hash TEXT NOT NULL, label_count INTEGER NOT NULL DEFAULT 1,
        tape_mm TEXT, total_length_mm REAL, error TEXT, error_code TEXT, finished_at REAL,
        reprint_of TEXT)""",
    "CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS jobs_hash ON jobs(payload_hash, created_at)",
    """CREATE TABLE IF NOT EXISTS assets (
        id TEXT PRIMARY KEY, filename TEXT NOT NULL, mime TEXT NOT NULL, width INTEGER, height INTEGER,
        created_at REAL NOT NULL)""",
]


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            for stmt in SCHEMA:
                self._conn.execute(stmt)

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def one(self, sql: str, params: tuple | dict = ()) -> dict | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    # ---- settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, json.dumps(value)))

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def now() -> float:
    return time.time()
