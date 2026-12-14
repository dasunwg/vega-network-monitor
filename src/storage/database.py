from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from .settings_manager import get_app_data_dir


class DatabaseManager:
    """SQLite storage for historical telemetry and update-check audit logs."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.path = db_path or (get_app_data_dir() / "vega.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
            except sqlite3.Error:
                pass
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS traffic_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    adapter_name TEXT NOT NULL,
                    rx_bps REAL NOT NULL,
                    tx_bps REAL NOT NULL,
                    total_rx_bytes INTEGER NOT NULL,
                    total_tx_bytes INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_traffic_samples_ts ON traffic_samples(ts)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS totals_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    total_rx_bytes INTEGER NOT NULL DEFAULT 0,
                    total_tx_bytes INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS update_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    installed_version TEXT NOT NULL,
                    detected_version TEXT,
                    status TEXT NOT NULL,
                    message TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS connection_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    event_type TEXT NOT NULL,
                    adapter_name TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_connection_events_ts ON connection_events(ts)"
            )

    def get_persisted_totals(self) -> tuple[int, int]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT total_rx_bytes, total_tx_bytes FROM totals_state WHERE id = 1"
            ).fetchone()
            if row:
                return int(row["total_rx_bytes"]), int(row["total_tx_bytes"])
            return 0, 0

    def save_persisted_totals(self, total_rx_bytes: int, total_tx_bytes: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO totals_state (id, total_rx_bytes, total_tx_bytes, updated_at)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    total_rx_bytes = excluded.total_rx_bytes,
                    total_tx_bytes = excluded.total_tx_bytes,
                    updated_at = excluded.updated_at
                """,
                (int(total_rx_bytes), int(total_tx_bytes), time.time()),
            )

    def record_sample(
        self,
        adapter_name: str,
        rx_bps: float,
        tx_bps: float,
        total_rx_bytes: int,
        total_tx_bytes: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO traffic_samples (ts, adapter_name, rx_bps, tx_bps, total_rx_bytes, total_tx_bytes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (time.time(), adapter_name, rx_bps, tx_bps, total_rx_bytes, total_tx_bytes),
            )

    def record_sample_and_totals(
        self,
        adapter_name: str,
        rx_bps: float,
        tx_bps: float,
        total_rx_bytes: int,
        total_tx_bytes: int,
    ) -> None:
        """Persists both totals_state and traffic_samples in a single SQLite transaction."""
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO totals_state (id, total_rx_bytes, total_tx_bytes, updated_at)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    total_rx_bytes = excluded.total_rx_bytes,
                    total_tx_bytes = excluded.total_tx_bytes,
                    updated_at = excluded.updated_at
                """,
                (int(total_rx_bytes), int(total_tx_bytes), now),
            )
            conn.execute(
                """
                INSERT INTO traffic_samples (ts, adapter_name, rx_bps, tx_bps, total_rx_bytes, total_tx_bytes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, adapter_name, float(rx_bps), float(tx_bps), int(total_rx_bytes), int(total_tx_bytes)),
            )

    def query_samples_since(self, since_ts: float, limit: int = 3600) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT ts, adapter_name, rx_bps, tx_bps, total_rx_bytes, total_tx_bytes
                FROM traffic_samples
                WHERE ts >= ?
                ORDER BY ts ASC
                LIMIT ?
                """,
                (float(since_ts), max(1, int(limit))),
            ).fetchall()
            return [dict(r) for r in rows]

    def record_connection_event(self, event_type: str, adapter_name: str, detail: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO connection_events (ts, event_type, adapter_name, detail)
                VALUES (?, ?, ?, ?)
                """,
                (time.time(), event_type, adapter_name, detail),
            )

    def recent_connection_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT ts, event_type, adapter_name, detail
                FROM connection_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
            return [dict(r) for r in rows]

    def prune_old_samples(self, retention_days: int) -> int:
        if retention_days <= 0:
            return 0
        cutoff = time.time() - (retention_days * 86400)
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM traffic_samples WHERE ts < ?", (cutoff,))
            conn.execute("DELETE FROM connection_events WHERE ts < ?", (cutoff,))
            return cur.rowcount

    def log_update_event(
        self,
        installed_version: str,
        detected_version: str | None,
        status: str,
        message: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO update_history (ts, installed_version, detected_version, status, message)
                VALUES (?, ?, ?, ?, ?)
                """,
                (time.time(), installed_version, detected_version, status, message),
            )

    def recent_update_events(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT ts, installed_version, detected_version, status, message FROM update_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
