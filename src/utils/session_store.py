"""One transactional SQLite store per workspace, with one-time legacy import."""

from contextlib import contextmanager
import sqlite3
import hashlib
import os
import json
from pathlib import Path
from typing import Any

from langchain_core.messages import BaseMessage, messages_from_dict, messages_to_dict

from src.utils.logging import get_logger

logger = get_logger(__name__)

SESSIONS_DIR = (
    Path(os.getenv("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")
    / "sessions"
    / "sample"
)
INDEX_FILE = SESSIONS_DIR / "index.json"


def _session_file_name(session_id: str) -> str:
    """Stable filename for a session (safe for all filesystems)."""
    h = hashlib.sha256(session_id.encode()).hexdigest()[:16]
    return f"{h}.json"


class SessionStore:
    """Thread-safe persistent store for chat sessions."""

    def __init__(self, storage_dir: Path | None = None) -> None:
        self.storage_dir = storage_dir or SESSIONS_DIR
        self.index_path = self.storage_dir / "index.json"
        self.database = self.storage_dir / "history.sqlite3"
        self._ensure_dir()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.database, timeout=5)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _ensure_dir(self):
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS sessions (session_id TEXT PRIMARY KEY, last_accessed TEXT NOT NULL, message_count INTEGER NOT NULL, payload TEXT NOT NULL)"
            )
            if conn.execute("PRAGMA user_version").fetchone()[0]:
                return
            if self.index_path.exists():
                index = json.loads(self.index_path.read_text(encoding="utf-8"))
                for entry in index["entries"]:
                    sid = entry["session_id"]
                    path = self.storage_dir / _session_file_name(sid)
                    if not path.is_file():
                        continue
                    existing = json.loads(path.read_text(encoding="utf-8"))
                    if existing.get("session_id") != sid:
                        raise ValueError("Legacy session identifier mismatch")
                    raw = existing["messages"]
                    messages_from_dict(raw)
                    conn.execute(
                        "INSERT OR IGNORE INTO sessions VALUES (?,?,?,?)",
                        (sid, entry.get("last_accessed") or "", len(raw), json.dumps(raw)),
                    )
            conn.execute("PRAGMA user_version=1")

    def get_history(self, session_id: str) -> list[BaseMessage]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload FROM sessions WHERE session_id=?", (session_id,)
            ).fetchone()
        return list(messages_from_dict(json.loads(row[0]))) if row else []

    def save_history(
        self, session_id: str, messages: list[BaseMessage], last_accessed: str
    ) -> None:
        raw = json.dumps(messages_to_dict(messages), allow_nan=False)
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions VALUES (?,?,?,?)",
                (session_id, last_accessed, len(messages), raw),
            )

    def list_sessions(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            conn.row_factory = sqlite3.Row
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT session_id,message_count,last_accessed FROM sessions ORDER BY last_accessed DESC"
                )
            ]

    def delete_session(self, session_id: str) -> bool:
        with self.connect() as conn:
            return (
                conn.execute("DELETE FROM sessions WHERE session_id=?", (session_id,)).rowcount > 0
            )
