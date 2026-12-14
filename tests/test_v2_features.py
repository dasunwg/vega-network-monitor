from __future__ import annotations

import csv
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import psutil

from src.core.diagnostics import (
    LatencySample,
    NetworkDiagnosticsService,
    run_network_diagnostics,
)
from src.core.network_engine import NetworkEngineWorker, TelemetrySnapshot
from src.core.process_monitor import (
    CATEGORY_BACKGROUND,
    CATEGORY_FOREGROUND,
    CATEGORY_OTHER,
    CATEGORY_WINDOWS,
    classify_process,
)
from src.storage.database import DatabaseManager
from src.storage.exporter import export_connection_events_csv, export_traffic_samples_csv
from src.system.process_control import is_critical_process, terminate_process_safely
from src.ui.overview import OverviewPage


def test_v1_1_1_database_migration_preserves_data(tmp_path: Path) -> None:
    db_path = tmp_path / "vega.db"
    # Create legacy v1.1.1 schema and data
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE traffic_samples (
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
            """
            CREATE TABLE totals_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                total_rx_bytes INTEGER NOT NULL DEFAULT 0,
                total_tx_bytes INTEGER NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE update_history (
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
            "INSERT INTO totals_state (id, total_rx_bytes, total_tx_bytes, updated_at) VALUES (1, 123456, 7890, ?)",
            (time.time(),),
        )
        conn.execute(
            "INSERT INTO traffic_samples (ts, adapter_name, rx_bps, tx_bps, total_rx_bytes, total_tx_bytes) VALUES (?, 'Wi-Fi', 100.0, 50.0, 123456, 7890)",
            (time.time(),),
        )

    db = DatabaseManager(db_path)
    rx, tx = db.get_persisted_totals()
    assert rx == 123456
    assert tx == 7890
    samples = db.query_samples_since(0.0)
    assert len(samples) == 1

    db.record_sample_and_totals("Wi-Fi", 200.0, 100.0, 200000, 10000)
    assert db.get_persisted_totals() == (200000, 10000)
    assert len(db.query_samples_since(0.0)) == 2

    db.record_connection_event("connected", "Wi-Fi", "Link up")
    events = db.recent_connection_events(10)
    assert len(events) == 1
    assert events[0]["event_type"] == "connected"


def test_overview_skips_ui_updates_when_hidden() -> None:
    page = OverviewPage()
    snap = TelemetrySnapshot(
        connected=True,
        adapter_name="Wi-Fi",
        connection_type="Wi-Fi",
        link_speed_mbps=866,
        rx_bps=125_000.0,
        tx_bps=25_000.0,
        session_rx_bytes=1024 * 1024,
        session_tx_bytes=512 * 1024,
        total_rx_bytes=10 * 1024 * 1024,
        total_tx_bytes=2 * 1024 * 1024,
        uptime_seconds=42,
    )
    page.update_telemetry(snap, ui_visible=False)
    assert page.conn_adapter.text() == "Detecting..."
    assert page._dl_history[-1] == 125_000.0

    page.refresh_from_latest()
    assert page.conn_adapter.text() == "Wi-Fi"


def test_process_classification_and_end_task_safeguards() -> None:
    assert classify_process(4, "System", None, "NT AUTHORITY\\SYSTEM", set(), "alice") == CATEGORY_WINDOWS
    assert classify_process(1200, "chrome.exe", "C:\\Program Files\\chrome.exe", "PC\\alice", {1200}, "alice") == CATEGORY_FOREGROUND
    assert classify_process(1201, "updater.exe", "C:\\Users\\alice\\updater.exe", "PC\\alice", set(), "alice") == CATEGORY_BACKGROUND
    assert classify_process(1202, "daemon", None, "", set(), "alice") == CATEGORY_OTHER

    assert is_critical_process(4, "System")[0] is True
    assert is_critical_process(888, "lsass.exe")[0] is True
    assert is_critical_process(999, "svchost.exe")[0] is True

    res_prot = terminate_process_safely(888, "lsass.exe", 100.0)
    assert res_prot.success is False
    assert res_prot.status == "protected"

    fake_proc = MagicMock()
    fake_proc.name.return_value = "other.exe"
    fake_proc.create_time.return_value = 200.0
    with patch("src.system.process_control.psutil.Process", return_value=fake_proc):
        res_mismatch = terminate_process_safely(5555, "notepad.exe", 200.0)
        assert res_mismatch.success is False
        assert res_mismatch.status == "identity_mismatch"
        fake_proc.terminate.assert_not_called()

    fake_proc2 = MagicMock()
    fake_proc2.name.return_value = "notepad.exe"
    fake_proc2.create_time.return_value = 999.0
    with patch("src.system.process_control.psutil.Process", return_value=fake_proc2):
        res_reused = terminate_process_safely(5555, "notepad.exe", 200.0)
        assert res_reused.success is False
        assert res_reused.status == "identity_mismatch"

    fake_proc3 = MagicMock()
    fake_proc3.name.return_value = "notepad.exe"
    fake_proc3.create_time.return_value = 200.0
    with patch("src.system.process_control.psutil.Process", return_value=fake_proc3):
        res_ok = terminate_process_safely(5555, "notepad.exe", 200.0)
        assert res_ok.success is True
        assert res_ok.status == "terminated"
        fake_proc3.terminate.assert_called_once()

    with patch("src.system.process_control.psutil.Process", side_effect=psutil.AccessDenied()):
        res_denied = terminate_process_safely(5555, "notepad.exe", 200.0)
        assert res_denied.status == "access_denied"


def test_outage_detection_two_strike_rule_and_diagnostics() -> None:
    svc = NetworkDiagnosticsService()
    transitions: list[tuple[bool, str]] = []
    svc.outage_state_changed.connect(lambda active, detail: transitions.append((active, detail)))

    # 1st failure should NOT declare outage
    svc._handle_probe_result(LatencySample(time.time(), "1.1.1.1", None, False), local_link_up=True)
    assert svc.last_status().outage_active is False
    assert transitions == []

    # 2nd consecutive failure SHOULD declare outage
    svc._handle_probe_result(LatencySample(time.time(), "1.1.1.1", None, False), local_link_up=True)
    assert svc.last_status().outage_active is True
    assert len(transitions) == 1 and transitions[0][0] is True

    # Recovery clears outage
    svc._handle_probe_result(LatencySample(time.time(), "1.1.1.1", 18.0, True), local_link_up=True)
    assert svc.last_status().outage_active is False
    assert len(transitions) == 2 and transitions[1][0] is False

    with patch("src.core.diagnostics.ping_host", return_value=4.2), patch(
        "src.core.diagnostics.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]
    ), patch("src.core.diagnostics.check_internet_reachability", return_value=(True, 15.0, "1.1.1.1")):
        checks = run_network_diagnostics(True, "Wi-Fi", "192.168.1.1")
        assert len(checks) == 4
        assert all(c.status == "Pass" for c in checks)


def test_csv_export_outputs_collected_records(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "vega.db")
    db.record_sample_and_totals("Ethernet", 5000.0, 1200.0, 50000, 12000)
    db.record_connection_event("outage_started", "Ethernet", "External targets unreachable")

    traffic_csv = tmp_path / "traffic.csv"
    events_csv = tmp_path / "events.csv"
    assert export_traffic_samples_csv(db, traffic_csv) == 1
    assert export_connection_events_csv(db, events_csv) == 1

    with traffic_csv.open("r", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
        assert rows[0] == ["timestamp_utc", "adapter_name", "rx_bps", "tx_bps", "total_rx_bytes", "total_tx_bytes"]
        assert rows[1][1] == "Ethernet"

    with events_csv.open("r", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
        assert rows[0] == ["timestamp_utc", "event_type", "adapter_name", "detail"]
        assert rows[1][1] == "outage_started"
