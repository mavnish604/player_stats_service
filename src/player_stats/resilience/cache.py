import asyncio
import json
import sqlite3
import time
from collections import OrderedDict
from typing import Any


class MatchCache:
    """Two-tier L1 (in-memory LRU) + L2 (SQLite) cache with stale-while-error support."""

    def __init__(self, db_path: str = "player_stats_cache.db", max_memory_items: int = 512) -> None:
        self.db_path = db_path
        self.max_memory_items = max_memory_items
        self._memory: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._lock = asyncio.Lock()
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS match_stats_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def _memory_put(self, key: str, expires_at: float, payload: dict[str, Any]) -> None:
        if key in self._memory:
            self._memory.move_to_end(key)
        self._memory[key] = (expires_at, payload)
        while len(self._memory) > self.max_memory_items:
            self._memory.popitem(last=False)

    async def get(self, key: str, allow_stale: bool = False) -> tuple[dict[str, Any] | None, bool]:
        """Return (payload, is_stale). Returns (None, False) if not found."""
        now = time.time()
        async with self._lock:
            if key in self._memory:
                expires_at, payload = self._memory[key]
                self._memory.move_to_end(key)
                if now < expires_at:
                    return payload, False
                if allow_stale:
                    return payload, True

        row = await asyncio.to_thread(self._db_get, key)
        if row is None:
            return None, False

        payload_str, expires_at = row
        payload = json.loads(payload_str)
        is_stale = now >= expires_at
        if not is_stale or allow_stale:
            async with self._lock:
                self._memory_put(key, expires_at, payload)
            return payload, is_stale
        return None, False

    def _db_get(self, key: str) -> tuple[str, float] | None:
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "SELECT payload, expires_at FROM match_stats_cache WHERE cache_key = ?",
                (key,),
            )
            return cur.fetchone()

    async def set(self, key: str, payload: dict[str, Any], ttl_seconds: int) -> None:
        now = time.time()
        expires_at = now + ttl_seconds
        async with self._lock:
            self._memory_put(key, expires_at, payload)
        payload_str = json.dumps(payload)
        await asyncio.to_thread(self._db_set, key, payload_str, now, expires_at)

    def _db_set(self, key: str, payload_str: str, created_at: float, expires_at: float) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO match_stats_cache (cache_key, payload, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload = excluded.payload,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (key, payload_str, created_at, expires_at),
            )
            conn.commit()

    async def clear(self) -> None:
        async with self._lock:
            self._memory.clear()
        await asyncio.to_thread(self._db_clear)

    def _db_clear(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM match_stats_cache")
            conn.commit()
