from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


class SyncStore:
    """Local SQLite store for sync state and logs (runs on the Tally machine)."""

    def __init__(self, db_path: str):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sync_state (
                doctype TEXT PRIMARY KEY,
                last_modified TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sync_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doctype TEXT NOT NULL,
                name TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                message TEXT,
                synced_at TEXT NOT NULL,
                UNIQUE(doctype, name, action)
            );

            CREATE TABLE IF NOT EXISTS synced_docs (
                doctype TEXT NOT NULL,
                name TEXT NOT NULL,
                erp_modified TEXT,
                PRIMARY KEY (doctype, name)
            );
            """
        )
        self.conn.commit()

    def get_last_modified(self, doctype: str) -> str | None:
        row = self.conn.execute(
            "SELECT last_modified FROM sync_state WHERE doctype = ?", (doctype,)
        ).fetchone()
        return row["last_modified"] if row else None

    def set_last_modified(self, doctype: str, last_modified: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """
            INSERT INTO sync_state (doctype, last_modified, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(doctype) DO UPDATE SET
                last_modified = excluded.last_modified,
                updated_at = excluded.updated_at
            """,
            (doctype, last_modified, now),
        )
        self.conn.commit()

    def is_already_synced(self, doctype: str, name: str, erp_modified: str) -> bool:
        row = self.conn.execute(
            "SELECT erp_modified FROM synced_docs WHERE doctype = ? AND name = ?",
            (doctype, name),
        ).fetchone()
        return bool(row and row["erp_modified"] == erp_modified)

    def mark_synced(self, doctype: str, name: str, erp_modified: str) -> None:
        self.conn.execute(
            """
            INSERT INTO synced_docs (doctype, name, erp_modified)
            VALUES (?, ?, ?)
            ON CONFLICT(doctype, name) DO UPDATE SET erp_modified = excluded.erp_modified
            """,
            (doctype, name, erp_modified),
        )
        self.conn.commit()

    def log(self, doctype: str, name: str, action: str, status: str, message: str = "") -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """
            INSERT INTO sync_log (doctype, name, action, status, message, synced_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(doctype, name, action) DO UPDATE SET
                status = excluded.status,
                message = excluded.message,
                synced_at = excluded.synced_at
            """,
            (doctype, name, action, status, message, now),
        )
        self.conn.commit()

    def count_synced_by_doctype(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT doctype, COUNT(*) AS cnt FROM synced_docs GROUP BY doctype"
        ).fetchall()
        return {row["doctype"]: row["cnt"] for row in rows}

    def recent_failures(self, limit: int = 10) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT doctype, name, message, synced_at FROM sync_log
            WHERE status = 'Failed'
            ORDER BY synced_at DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def reset_state(self, doctypes: list[str] | None = None) -> None:
        if doctypes:
            for doctype in doctypes:
                self.conn.execute("DELETE FROM sync_state WHERE doctype = ?", (doctype,))
                self.conn.execute("DELETE FROM synced_docs WHERE doctype = ?", (doctype,))
        else:
            self.conn.execute("DELETE FROM sync_state")
            self.conn.execute("DELETE FROM synced_docs")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
