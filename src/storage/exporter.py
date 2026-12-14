from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from src.storage.database import DatabaseManager


def _iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()


def export_traffic_samples_csv(
    db: DatabaseManager,
    output_path: Path,
    since_ts: float = 0.0,
    limit: int = 10000,
) -> int:
    """Exports actually collected traffic samples from SQLite to a CSV file. Returns row count."""
    rows = db.query_samples_since(since_ts=since_ts, limit=limit)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["timestamp_utc", "adapter_name", "rx_bps", "tx_bps", "total_rx_bytes", "total_tx_bytes"])
        for r in rows:
            writer.writerow(
                [
                    _iso_utc(r["ts"]),
                    r["adapter_name"],
                    f"{float(r['rx_bps']):.2f}",
                    f"{float(r['tx_bps']):.2f}",
                    int(r["total_rx_bytes"]),
                    int(r["total_tx_bytes"]),
                ]
            )
    return len(rows)


def export_connection_events_csv(
    db: DatabaseManager,
    output_path: Path,
    limit: int = 1000,
) -> int:
    """Exports actually recorded connection/outage events from SQLite to a CSV file. Returns row count."""
    rows = db.recent_connection_events(limit=limit)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["timestamp_utc", "event_type", "adapter_name", "detail"])
        for r in rows:
            writer.writerow(
                [
                    _iso_utc(r["ts"]),
                    r["event_type"],
                    r["adapter_name"],
                    r["detail"],
                ]
            )
    return len(rows)
