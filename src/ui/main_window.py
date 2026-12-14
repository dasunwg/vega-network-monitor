from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from src.core.app_controller import AppController
from src.core.network_engine import TelemetrySnapshot
from src.core.update_manager import UpdateState
from src.storage.exporter import export_connection_events_csv, export_traffic_samples_csv
from src.system.theme_detector import ThemeMode, WindowsThemeWatcher, detect_windows_app_theme
from src.system.tray import TrayManager, create_vega_icon
from src.ui.network_details import NetworkDetailsPage
from src.ui.overview import OverviewPage, format_uptime
from src.ui.processes import ProcessesPage
from src.ui.settings import SettingsPage
from src.ui.theme import build_app_qss, get_palette
from src.ui.title_bar import TitleBar

logger = logging.getLogger("vega.ui")


_WM_NCCALCSIZE = 0x0083
_WM_NCHITTEST = 0x0084
_GWL_STYLE = -16
_WS_CAPTION = 0x00C00000
_WS_THICKFRAME = 0x00040000
_WS_MINIMIZEBOX = 0x00020000
_WS_MAXIMIZEBOX = 0x00010000
_SM_CXSIZEFRAME = 32
_SM_CYSIZEFRAME = 33
_SM_CXPADDEDBORDER = 92


class _NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]


class MainWindow(QMainWindow):
    """Frameless Windows desktop shell with native Aero Snap, resize, and tray support."""

    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.controller = controller
        self._force_quit = False
        self._win_style_applied = False
        self._telemetry_log_count = 0
        self._theme_mode = detect_windows_app_theme()
        self._tray_update_check_pending = False

        self.setWindowTitle("VEGA — Network Monitor")
        self.setWindowIcon(create_vega_icon())
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setMinimumSize(1080, 660)
        self.resize(1220, 740)

        central = QWidget()
        central.setObjectName("MainContainer")
        self.setCentralWidget(central)

        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.title_bar = TitleBar(self, controller.version)
        self.title_bar.open_updates_requested.connect(lambda: self._switch_page(3))
        outer.addWidget(self.title_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.sidebar = self._build_sidebar()
        body.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.overview_page = OverviewPage()
        self.processes_page = ProcessesPage()
        self.details_page = NetworkDetailsPage()
        self.settings_page = SettingsPage(controller)

        self.stack.addWidget(self.overview_page)
        self.stack.addWidget(self.processes_page)
        self.stack.addWidget(self.details_page)
        self.stack.addWidget(self.settings_page)
        body.addWidget(self.stack, 1)

        outer.addLayout(body, 1)

        self.overview_page.inspect_requested.connect(lambda: self._switch_page(2))
        self.overview_page.nav_toggle_requested.connect(self.toggle_sidebar)
        self.overview_page.export_csv_requested.connect(self._export_traffic_csv)
        self.processes_page.nav_toggle_requested.connect(self.toggle_sidebar)
        self.processes_page.refresh_requested.connect(controller.process_service.refresh)
        self.details_page.nav_toggle_requested.connect(self.toggle_sidebar)
        self.settings_page.nav_toggle_requested.connect(self.toggle_sidebar)
        self.details_page.refresh_btn.clicked.connect(self._refresh_network_details)
        self.details_page.monitor_adapter_requested.connect(lambda name: controller.set_selected_adapter(name or None))
        self.details_page.run_diagnostics_requested.connect(controller.run_diagnostics)
        self.details_page.export_events_requested.connect(self._export_events_csv)
        self.settings_page.settings_applied.connect(self._apply_display_preferences)

        controller.telemetry_updated.connect(self._on_telemetry)
        controller.process_service.snapshot_ready.connect(self.processes_page.set_snapshot)
        controller.details_service.adapters_updated.connect(self.details_page.set_adapters)
        controller.details_service.public_ip_updated.connect(self.details_page.set_public_ip)
        controller.update_manager.status_changed.connect(self._on_update_status)
        controller.diagnostics_service.latency_updated.connect(self._on_latency_updated)
        controller.diagnostics_service.diagnostics_completed.connect(self.details_page.set_diagnostics_results)

        self.tray_manager = TrayManager(self, initial_theme=self._theme_mode)
        self.tray_manager.show_requested.connect(self._restore_from_tray)
        self.tray_manager.check_updates_requested.connect(self._on_tray_check_updates)
        self.tray_manager.exit_requested.connect(self._exit_app)

        self.theme_watcher = WindowsThemeWatcher(initial_theme=self._theme_mode, parent=self)
        self.theme_watcher.theme_changed.connect(self.apply_theme)
        self.apply_theme(self._theme_mode)

        self._apply_display_preferences()
        self.set_sidebar_visible(bool(controller.settings.get("sidebar_visible", True)), persist=False)
        default_page = str(controller.settings.get("default_page", "overview"))
        page_index = {"overview": 0, "processes": 1, "network_details": 2, "settings": 3}.get(default_page, 0)
        self._switch_page(page_index)

    def apply_theme(self, mode: ThemeMode) -> None:
        self._theme_mode = mode
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_app_qss(mode))
        p = get_palette(mode)
        self.eng_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {p['secondary']};")
        self.sidebar_interval.setStyleSheet(
            f"font-family: Consolas, monospace; font-size: 11px; color: {p['text_muted']};"
        )
        self.sidebar_adapter.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        self.sidebar_uptime.setStyleSheet(
            f"font-family: Consolas, monospace; font-size: 11px; color: {p['text']};"
        )
        self.title_bar.apply_theme(mode)
        self.overview_page.apply_theme(mode)
        self.processes_page.apply_theme(mode)
        self.details_page.apply_theme(mode)
        self.settings_page.apply_theme(mode)
        self.tray_manager.apply_theme(mode)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if sys.platform == "win32" and not self._win_style_applied:
            self._win_style_applied = True
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, _GWL_STYLE)
            user32.SetWindowLongW(
                hwnd,
                _GWL_STYLE,
                style | _WS_THICKFRAME | _WS_MINIMIZEBOX | _WS_MAXIMIZEBOX | _WS_CAPTION,
            )
        self._sync_active_polling()

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self.title_bar.set_maximized(self.isMaximized())
        super().changeEvent(event)

    def nativeEvent(self, eventType, message):  # type: ignore[override]
        if sys.platform == "win32" and eventType == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == _WM_NCCALCSIZE and msg.wParam:
                if ctypes.windll.user32.IsZoomed(msg.hWnd):
                    params = _NCCALCSIZE_PARAMS.from_address(msg.lParam)
                    user32 = ctypes.windll.user32
                    fx = user32.GetSystemMetrics(_SM_CXSIZEFRAME) + user32.GetSystemMetrics(_SM_CXPADDEDBORDER)
                    fy = user32.GetSystemMetrics(_SM_CYSIZEFRAME) + user32.GetSystemMetrics(_SM_CXPADDEDBORDER)
                    params.rgrc[0].left += fx
                    params.rgrc[0].right -= fx
                    params.rgrc[0].top += fy
                    params.rgrc[0].bottom -= fy
                return True, 0

            if msg.message == _WM_NCHITTEST:
                x = ctypes.c_short(msg.lParam & 0xFFFF).value
                y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                dpr = self.devicePixelRatioF()
                local = self.mapFromGlobal(QPoint(int(x / dpr), int(y / dpr)))
                w, h = self.width(), self.height()
                margin = 6

                if not self.isMaximized():
                    left = local.x() < margin
                    right = local.x() >= w - margin
                    top = local.y() < margin
                    bottom = local.y() >= h - margin

                    if top and left:
                        return True, 13  # HTTOPLEFT
                    if top and right:
                        return True, 14  # HTTOPRIGHT
                    if bottom and left:
                        return True, 16  # HTBOTTOMLEFT
                    if bottom and right:
                        return True, 17  # HTBOTTOMRIGHT
                    if left:
                        return True, 10  # HTLEFT
                    if right:
                        return True, 11  # HTRIGHT
                    if top:
                        return True, 12  # HTTOP
                    if bottom:
                        return True, 15  # HTBOTTOM

                tb_pos = self.title_bar.mapFrom(self, local)
                if self.title_bar.rect().contains(tb_pos) and self.title_bar.is_caption_drag_area(tb_pos):
                    return True, 2  # HTCAPTION

        return super().nativeEvent(eventType, message)

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        lay = QVBoxLayout(sidebar)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(4)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        self.nav_buttons: list[QPushButton] = []
        for idx, label in enumerate(("Overview", "Processes", "Network Details", "Settings")):
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked, i=idx: self._switch_page(i))
            self.nav_group.addButton(btn, idx)
            self.nav_buttons.append(btn)
            lay.addWidget(btn)

        lay.addStretch(1)

        status_card = QFrame()
        status_card.setObjectName("SubCard")
        s_lay = QVBoxLayout(status_card)
        s_lay.setContentsMargins(10, 8, 10, 8)
        s_lay.setSpacing(4)

        top = QHBoxLayout()
        self.eng_lbl = QLabel("● Engine Active")
        self.sidebar_interval = QLabel("1.0s")
        top.addWidget(self.eng_lbl)
        top.addStretch(1)
        top.addWidget(self.sidebar_interval)
        s_lay.addLayout(top)

        self.sidebar_adapter = QLabel("Detecting...")
        self.sidebar_uptime = QLabel("Uptime: 00d 00h 00m")
        s_lay.addWidget(self.sidebar_adapter)
        s_lay.addWidget(self.sidebar_uptime)

        lay.addWidget(status_card)
        return sidebar

    def set_sidebar_visible(self, visible: bool, persist: bool = True) -> None:
        self.sidebar.setVisible(visible)
        tip = "Hide navigation menu" if visible else "Show navigation menu"
        for page in (self.overview_page, self.processes_page, self.details_page, self.settings_page):
            page.nav_toggle_btn.setToolTip(tip)
        if persist:
            self.controller.settings.set("sidebar_visible", visible)

    def toggle_sidebar(self) -> None:
        self.set_sidebar_visible(not self.sidebar.isVisible(), persist=True)

    def _sync_active_polling(self) -> None:
        visible = self.isVisible() and not self.isMinimized()
        curr = self.stack.currentWidget()
        self.controller.set_details_polling_active(visible and curr is self.details_page)
        self.controller.set_processes_polling_active(visible and curr is self.processes_page)

    def _switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if 0 <= index < len(self.nav_buttons):
            self.nav_buttons[index].setChecked(True)
        curr = self.stack.currentWidget()
        if curr is self.overview_page:
            self.overview_page.refresh_from_latest()
        elif curr is self.details_page:
            self.details_page.set_recent_events(self.controller.db.recent_connection_events(20))
        self._sync_active_polling()

    def _on_latency_updated(self, _sample, status) -> None:
        if self.isVisible() and not self.isMinimized() and self.stack.currentWidget() is self.overview_page:
            self.overview_page.update_outage_status(status)

    def _export_traffic_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Traffic History", "vega_traffic_history.csv", "CSV Files (*.csv)")
        if not path:
            return
        try:
            count = export_traffic_samples_csv(self.controller.db, Path(path))
            QMessageBox.information(self, "Export Complete", f"Exported {count} traffic samples to:\n{path}")
        except OSError as exc:
            QMessageBox.warning(self, "Export Failed", f"Could not write CSV file: {exc}")

    def _export_events_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Connection History", "vega_connection_events.csv", "CSV Files (*.csv)")
        if not path:
            return
        try:
            count = export_connection_events_csv(self.controller.db, Path(path))
            QMessageBox.information(self, "Export Complete", f"Exported {count} connection events to:\n{path}")
        except OSError as exc:
            QMessageBox.warning(self, "Export Failed", f"Could not write CSV file: {exc}")

    def _refresh_network_details(self) -> None:
        self.controller.details_service.refresh_adapters(force=True)
        self.controller.details_service.refresh_public_ip(force=True)

    def _apply_display_preferences(self) -> None:
        s = self.controller.settings
        speed_unit = str(s.get("speed_unit", "Mbps"))
        data_unit = str(s.get("data_unit", "GB"))
        interval_ms = int(s.get("refresh_interval_ms", 1000))
        self.overview_page.set_units(speed_unit, data_unit)
        self.overview_page.set_interval_label(interval_ms)
        self.sidebar_interval.setText(f"{interval_ms / 1000:.1f}s")
        self.set_sidebar_visible(bool(s.get("sidebar_visible", True)), persist=False)

    def _on_telemetry(self, snap: TelemetrySnapshot) -> None:
        self._telemetry_log_count += 1
        if self._telemetry_log_count <= 2 or self._telemetry_log_count % 30 == 0:
            logger.info(
                "MainWindow._on_telemetry #%d received: adapter=%r connected=%s rx_bps=%.1f tx_bps=%.1f uptime=%ds",
                self._telemetry_log_count,
                snap.adapter_name,
                snap.connected,
                snap.rx_bps,
                snap.tx_bps,
                snap.uptime_seconds,
            )
        ui_visible = self.isVisible() and not self.isMinimized()
        overview_visible = ui_visible and self.stack.currentWidget() is self.overview_page
        self.overview_page.update_telemetry(snap, ui_visible=overview_visible)
        if ui_visible:
            self.sidebar_adapter.setText(snap.adapter_name)
            self.sidebar_uptime.setText(f"Uptime: {format_uptime(snap.uptime_seconds)[:11]}")
            if self.stack.currentWidget() is self.details_page:
                self.details_page.update_adapter_speeds(snap.adapter_speeds)

    def _on_tray_check_updates(self) -> None:
        curr_state = self.controller.update_manager.current_snapshot().state
        if curr_state in (
            UpdateState.CHECKING,
            UpdateState.DOWNLOADING,
            UpdateState.VERIFYING,
            UpdateState.INSTALLING,
        ):
            self.tray_manager.show_notification(
                "VEGA Updates",
                "An update check or download is already in progress.",
            )
            return
        self._tray_update_check_pending = True
        self.controller.update_manager.check_for_updates()

    def _on_update_status(self, snap) -> None:
        self.title_bar.set_update_status(snap)
        self.settings_page.updates_section.apply_snapshot(snap)
        self.tray_manager.set_update_checking(snap.state == UpdateState.CHECKING)

        if self._tray_update_check_pending and snap.state in (
            UpdateState.UPDATE_AVAILABLE,
            UpdateState.UP_TO_DATE,
            UpdateState.FAILED,
        ):
            self._tray_update_check_pending = False
            if snap.state == UpdateState.UPDATE_AVAILABLE:
                self.tray_manager.show_notification(
                    "VEGA Update Available",
                    f"VEGA v{snap.latest_version} is available. Open VEGA to update.",
                    QSystemTrayIcon.MessageIcon.Information,
                )
            elif snap.state == UpdateState.UP_TO_DATE:
                self.tray_manager.show_notification(
                    "VEGA is Up to Date",
                    f"You are running the latest version (v{snap.installed_version}).",
                    QSystemTrayIcon.MessageIcon.Information,
                )
            else:
                self.tray_manager.show_notification(
                    "Update Check Failed",
                    snap.message or "Unable to check for updates.",
                    QSystemTrayIcon.MessageIcon.Warning,
                )

    def restore_from_external_launch(self) -> None:
        self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        if self.isMinimized():
            self.setWindowState(
                (self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
            )
        if self.isMaximized():
            self.showMaximized()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        snap = self.controller.last_snapshot()
        if snap is not None:
            self.sidebar_adapter.setText(snap.adapter_name)
            self.sidebar_uptime.setText(f"Uptime: {format_uptime(snap.uptime_seconds)[:11]}")
        if self.stack.currentWidget() is self.overview_page:
            self.overview_page.refresh_from_latest()
        self._sync_active_polling()

    def cleanup_on_quit(self) -> None:
        self.theme_watcher.stop()
        self.tray_manager.hide()

    def _exit_app(self) -> None:
        self._force_quit = True
        self.theme_watcher.stop()
        self.tray_manager.hide()
        self.controller.shutdown()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._force_quit and self.controller.settings.get("minimize_to_tray", True):
            event.ignore()
            self.hide()
            self._sync_active_polling()
            return
        self.theme_watcher.stop()
        self.tray_manager.hide()
        self.controller.shutdown()
        event.accept()
