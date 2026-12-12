from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.core.app_controller import AppController
from src.core.network_engine import TelemetrySnapshot
from src.system.tray import TrayManager, create_vega_icon
from src.ui.network_details import NetworkDetailsPage
from src.ui.overview import OverviewPage, format_uptime
from src.ui.settings import SettingsPage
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
        self.title_bar.open_updates_requested.connect(lambda: self._switch_page(2))
        outer.addWidget(self.title_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.sidebar = self._build_sidebar()
        body.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.overview_page = OverviewPage()
        self.details_page = NetworkDetailsPage()
        self.settings_page = SettingsPage(controller)

        self.stack.addWidget(self.overview_page)
        self.stack.addWidget(self.details_page)
        self.stack.addWidget(self.settings_page)
        body.addWidget(self.stack, 1)

        outer.addLayout(body, 1)

        self.overview_page.inspect_requested.connect(lambda: self._switch_page(1))
        self.overview_page.nav_toggle_requested.connect(self.toggle_sidebar)
        self.details_page.nav_toggle_requested.connect(self.toggle_sidebar)
        self.settings_page.nav_toggle_requested.connect(self.toggle_sidebar)
        self.details_page.refresh_btn.clicked.connect(self._refresh_network_details)
        self.settings_page.settings_applied.connect(self._apply_display_preferences)

        controller.telemetry_updated.connect(self._on_telemetry)
        controller.details_service.adapters_updated.connect(self.details_page.set_adapters)
        controller.details_service.public_ip_updated.connect(self.details_page.set_public_ip)
        controller.update_manager.status_changed.connect(self._on_update_status)

        self.tray_manager = TrayManager(self)
        self.tray_manager.show_requested.connect(self._restore_from_tray)
        self.tray_manager.exit_requested.connect(self._exit_app)

        self._apply_display_preferences()
        self.set_sidebar_visible(bool(controller.settings.get("sidebar_visible", True)), persist=False)
        default_page = str(controller.settings.get("default_page", "overview"))
        page_index = {"overview": 0, "network_details": 1, "settings": 2}.get(default_page, 0)
        self._switch_page(page_index)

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
        for idx, label in enumerate(("Overview", "Network Details", "Settings")):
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
        eng_lbl = QLabel("● Engine Active")
        eng_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #006C4E;")
        self.sidebar_interval = QLabel("1.0s")
        self.sidebar_interval.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; color: #464554;")
        top.addWidget(eng_lbl)
        top.addStretch(1)
        top.addWidget(self.sidebar_interval)
        s_lay.addLayout(top)

        self.sidebar_adapter = QLabel("Detecting...")
        self.sidebar_adapter.setStyleSheet("font-size: 11px; color: #464554;")
        self.sidebar_uptime = QLabel("Uptime: 00d 00h 00m")
        self.sidebar_uptime.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; color: #1B1B23;")
        s_lay.addWidget(self.sidebar_adapter)
        s_lay.addWidget(self.sidebar_uptime)

        lay.addWidget(status_card)
        return sidebar

    def set_sidebar_visible(self, visible: bool, persist: bool = True) -> None:
        self.sidebar.setVisible(visible)
        tip = "Hide navigation menu" if visible else "Show navigation menu"
        for page in (self.overview_page, self.details_page, self.settings_page):
            page.nav_toggle_btn.setToolTip(tip)
        if persist:
            self.controller.settings.set("sidebar_visible", visible)

    def toggle_sidebar(self) -> None:
        self.set_sidebar_visible(not self.sidebar.isVisible(), persist=True)

    def _switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if 0 <= index < len(self.nav_buttons):
            self.nav_buttons[index].setChecked(True)

    def _refresh_network_details(self) -> None:
        self.controller.details_service.refresh_adapters()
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
        self.overview_page.update_telemetry(snap)
        self.sidebar_adapter.setText(snap.adapter_name)
        self.sidebar_uptime.setText(f"Uptime: {format_uptime(snap.uptime_seconds)[:11]}")

    def _on_update_status(self, snap) -> None:
        self.title_bar.set_update_status(snap)
        self.settings_page.updates_section.apply_snapshot(snap)

    def restore_from_external_launch(self) -> None:
        self._restore_from_tray()
        self.raise_()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()

    def cleanup_on_quit(self) -> None:
        self.tray_manager.hide()

    def _exit_app(self) -> None:
        self._force_quit = True
        self.tray_manager.hide()
        self.controller.shutdown()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._force_quit and self.controller.settings.get("minimize_to_tray", True):
            event.ignore()
            self.hide()
            return
        self.tray_manager.hide()
        self.controller.shutdown()
        event.accept()
