"""SQLite persistence for runtime API keys and registration settings.

Only keys added while the server runs (self-registration, admin-created,
rotated) live here. Keys from ``BOT_API_KEYS`` stay in the environment.
The server keeps an in-memory dict as its lookup cache and writes every
change through, so authentication never touches the database.
"""

from __future__ import annotations

import sqlite3
import time
from typing import Dict, Optional

# ponytail: keys are stored in plaintext, protected only by the file's
# permissions. Store hashes instead if the DB file could leave the server.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS api_keys (
    api_key TEXT PRIMARY KEY,
    player_id TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class KeyStore:
    """One SQLite file, or ``:memory:`` when persistence is off."""

    def __init__(self, path: str) -> None:
        # The server is one asyncio thread, but FastAPI may run sync code
        # in a worker thread, so the connection must not be thread-bound.
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def load_keys(self) -> Dict[str, str]:
        rows = self._db.execute("SELECT api_key, player_id FROM api_keys")
        return dict(rows.fetchall())

    def add_key(self, api_key: str, player_id: str, source: str) -> None:
        """``source`` is ``register`` or ``admin``; only ``register``
        counts toward the registration cap."""
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO api_keys VALUES (?, ?, ?, ?)",
                (api_key, player_id, source, time.time()),
            )

    def remove_player(self, player_id: str) -> None:
        with self._db:
            self._db.execute(
                "DELETE FROM api_keys WHERE player_id = ?", (player_id,)
            )

    def source_of(self, player_id: str) -> Optional[str]:
        """None for players whose keys come only from the environment."""
        row = self._db.execute(
            "SELECT source FROM api_keys WHERE player_id = ? LIMIT 1",
            (player_id,),
        ).fetchone()
        return None if row is None else row[0]

    def count_registered(self) -> int:
        row = self._db.execute(
            "SELECT COUNT(DISTINCT player_id) FROM api_keys"
            " WHERE source = 'register'"
        ).fetchone()
        return int(row[0])

    def get_setting(
        self, name: str, default: Optional[str] = None
    ) -> Optional[str]:
        row = self._db.execute(
            "SELECT value FROM settings WHERE name = ?", (name,)
        ).fetchone()
        return default if row is None else row[0]

    def set_setting(self, name: str, value: str) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value)
            )
