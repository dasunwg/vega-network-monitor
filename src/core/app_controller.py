from __future__ import annotations

import logging
import sys
import time
from collections import deque
from pathlib import Path

from packaging.version import InvalidVersion, Version
from PySide6.QtCore import QObject, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import QApplication

from src.core.diagnostics import NetworkDiagnosticsService
from src.core.network_details import NetworkDetailsService
from src.core.network_engine import NetworkEngine, TelemetrySnapshot
from src.core.process_monitor import ProcessMonitorService
from src.core.update_manager import UpdateManager, UpdateState
from src.storage.database import DatabaseManager
from src.storage.settings_manager import SettingsManager, get_app_data_dir
from src.system.installer import launch_verified_installer
from src.system.startup import set_windows_startup

logger = logging.getLogger("vega.app")


def load_installed_version() -> str:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    version_file = base / "version.txt"
    if version_file.exists():
        return version_file.read_text(encoding="utf-8").strip() or "2.0.0-beta.1"
    return "2.0.0-beta.1"


def configure_logging() -> Path:
    log_dir = get_app_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "vega.log"
    logging.basicConfig(
        filename=str(log_file),
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    def _log_unhandled(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logging.getLogger("vega").critical("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))

    sys.excepthook = _log_unhandled
    return log_file


class AppController(QObject):
    """Coordinates monitoring engine, details service, settings, SQLite, and updater."""

    telemetry_updated = Signal(object)

    _MAX_HISTORY_POINTS = 3600  # 1 hour at 1Hz (~100 KB)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.log_path = configure_logging()
        self.version = load_installed_version()
        self.settings = SettingsManager()
        self.db = DatabaseManager()
        self._verify_post_update_version()

        total_rx, total_tx = self.db.get_persisted_totals()
        interval_ms = int(self.settings.get("refresh_interval_ms", 1000))

        self.engine = NetworkEngine(total_rx, total_tx, interval_ms)
        self.details_service = NetworkDetailsService(self)
        self.process_service = ProcessMonitorService(self)
        self.diagnostics_service = NetworkDiagnosticsService(self)
        self.update_manager = UpdateManager(self.version, self.settings, self.db, self)

        self._last_snapshot: TelemetrySnapshot | None = None
        self._last_conn_state: tuple[str, bool] | None = None
        self._sample_counter = 0
        self._details_polling_active = False
        self.speed_history: deque[tuple[float, float, float]] = deque(maxlen=self._MAX_HISTORY_POINTS)

        self.engine.snapshot_ready.connect(self._on_snapshot)

        # Periodic network configuration refresh (every 30s, only while Network Details is visible)
        self._details_timer = QTimer(self)
        self._details_timer.setInterval(30_000)
        self._details_timer.timeout.connect(self.details_service.refresh_adapters)

        # Periodic retention pruning (once per hour)
        # Periodic process monitor refresh (every 3s, only while Processes tab is visible)
        self._processes_timer = QTimer(self)
        self._processes_timer.setInterval(3_000)
        self._processes_timer.timeout.connect(self.process_service.refresh)

        # Periodic latency & outage probe (every 10s, non-blocking)
        self._latency_timer = QTimer(self)
        self._latency_timer.setInterval(10_000)
        self._latency_timer.timeout.connect(self._probe_latency)
        self.diagnostics_service.outage_state_changed.connect(self._on_outage_changed)

        self._prune_timer = QTimer(self)
        self._prune_timer.setInterval(3600_000)
        self._prune_timer.timeout.connect(self._prune_history)

    def _verify_post_update_version(self) -> None:
        pending = self.settings.get("pending_update_version")
        if not pending:
            return
        self.settings.set("pending_update_version", None)
        try:
            if Version(self.version.lstrip("vV")) >= Version(str(pending).lstrip("vV")):
                self.db.log_update_event(self.version, str(pending), "installed", "Post-restart version verified.")
            else:
                self.db.log_update_event(self.version, str(pending), "install_mismatch", "Running version older than expected.")
        except InvalidVersion:
            logging.getLogger("vega").warning("Invalid version format during post-update verification")

    def start(self, check_updates: bool = True) -> None:
        logging.getLogger("vega").info("Starting VEGA v%s", self.version)
        self.engine.start()
        self._prune_history()
        self._prune_timer.start()
        self._latency_timer.start()

        if check_updates and self.settings.get("auto_check_updates", True):
            self.update_manager.check_for_updates()

    def set_details_polling_active(self, active: bool) -> None:
        """Enables or pauses periodic adapter detail polling to avoid background PowerShell overhead."""
        self._details_polling_active = bool(active)
        if self._details_polling_active:
            if not self._details_timer.isActive():
                self._details_timer.start()
            self.details_service.refresh_adapters()
        else:
            if self._details_timer.isActive():
                self._details_timer.stop()

    def set_processes_polling_active(self, active: bool) -> None:
        """Enables or pauses process enumeration polling to avoid background overhead."""
        if active:
            if not self._processes_timer.isActive():
                self._processes_timer.start()
            self.process_service.refresh()
        else:
            if self._processes_timer.isActive():
                self._processes_timer.stop()

    def _probe_latency(self) -> None:
        link_up = bool(self._last_snapshot.connected) if self._last_snapshot is not None else True
        self.diagnostics_service.probe_latency(link_up)

    def _on_outage_changed(self, outage_active: bool, detail: str) -> None:
        adapter = self._last_snapshot.adapter_name if self._last_snapshot is not None else "Unknown"
        event_type = "outage_started" if outage_active else "outage_restored"
        try:
            self.db.record_connection_event(event_type, adapter, detail)
        except Exception:
            logger.warning("Failed to record outage event", exc_info=True)

    def run_diagnostics(self) -> None:
        snap = self._last_snapshot
        connected = bool(snap.connected) if snap is not None else False
        adapter_name = snap.adapter_name if snap is not None else "Unknown"
        gateway = None
        for ad in self.details_service.cached_adapters():
            if ad.name == adapter_name:
                gateway = ad.default_gateway
                break
        self.diagnostics_service.run_diagnostics(connected, adapter_name, gateway)

    def set_selected_adapter(self, adapter_name: str | None) -> None:
        self.engine.set_selected_adapter(adapter_name)

    def last_snapshot(self) -> TelemetrySnapshot | None:
        return self._last_snapshot

    def _on_snapshot(self, snap: TelemetrySnapshot) -> None:
        self._last_snapshot = snap
        self._sample_counter += 1
        self.speed_history.append((time.time(), float(snap.rx_bps), float(snap.tx_bps)))

        if self._sample_counter <= 2 or self._sample_counter % 30 == 0:
            logger.info(
                "AppController._on_snapshot #%d received & emitting telemetry_updated: "
                "adapter=%r connected=%s rx_bps=%.1f tx_bps=%.1f uptime=%ds",
                self._sample_counter,
                snap.adapter_name,
                snap.connected,
                snap.rx_bps,
                snap.tx_bps,
                snap.uptime_seconds,
            )
        self.telemetry_updated.emit(snap)

        curr_conn = (snap.adapter_name, snap.connected)
        if self._last_conn_state is not None and curr_conn != self._last_conn_state:
            logger.info("Connection state changed: %s -> %s", self._last_conn_state, curr_conn)
            event_type = "connected" if snap.connected else "disconnected"
            if snap.connected and self._last_conn_state[1] and snap.adapter_name != self._last_conn_state[0]:
                event_type = "adapter_switched"
            try:
                self.db.record_connection_event(
                    event_type,
                    snap.adapter_name,
                    f"{self._last_conn_state[0]} ({'up' if self._last_conn_state[1] else 'down'}) -> "
                    f"{snap.adapter_name} ({'up' if snap.connected else 'down'})",
                )
            except Exception:
                logger.warning("Failed to record connection event", exc_info=True)
            if self._details_polling_active:
                self.details_service.refresh_adapters(force=True)
            if snap.connected:
                self.details_service.refresh_public_ip(force=False)
        self._last_conn_state = curr_conn

        if self._sample_counter % 10 == 0:
            self.db.record_sample_and_totals(
                snap.adapter_name,
                snap.rx_bps,
                snap.tx_bps,
                snap.total_rx_bytes,
                snap.total_tx_bytes,
            )

    def _prune_history(self) -> None:
        days = int(self.settings.get("retention_days", 30))
        self.db.prune_old_samples(days)

    def apply_startup_setting(self) -> None:
        enabled = bool(self.settings.get("launch_on_startup", False))
        minimized = bool(self.settings.get("start_minimized", False))
        set_windows_startup(enabled, minimized)

    def install_verified_update(self, installer_path: Path) -> None:
        if not installer_path or not installer_path.exists():
            self.update_manager._state = UpdateState.FAILED
            self.update_manager.status_changed.emit(
                self.update_manager.current_snapshot("Verified installer file is missing.")
            )
            return

        snap = self.update_manager.current_snapshot()
        if snap.latest_version:
            self.settings.set("pending_update_version", snap.latest_version)
        self.update_manager._state = UpdateState.INSTALLING
        self.update_manager.status_changed.emit(self.update_manager.current_snapshot("Installing update..."))
        self.shutdown()
        if launch_verified_installer(installer_path):
            QApplication.quit()
        else:
            self.settings.set("pending_update_version", None)
            self.update_manager._state = UpdateState.FAILED
            self.update_manager.status_changed.emit(
                self.update_manager.current_snapshot("Failed to launch the verified installer.")
            )

    def shutdown(self) -> None:
        self._details_timer.stop()
        self._processes_timer.stop()
        self._latency_timer.stop()
        self._prune_timer.stop()
        self.engine.stop()
        QThreadPool.globalInstance().waitForDone(2000)
        if self._last_snapshot is not None:
            self.db.record_sample_and_totals(
                self._last_snapshot.adapter_name,
                self._last_snapshot.rx_bps,
                self._last_snapshot.tx_bps,
                self._last_snapshot.total_rx_bytes,
                self._last_snapshot.total_tx_bytes,
            )
        logging.getLogger("vega").info("VEGA shutdown complete")
