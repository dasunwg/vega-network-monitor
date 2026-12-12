from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.app_controller import AppController
from src.system.theme_detector import ThemeMode
from src.ui.theme import get_palette
from src.ui.updates import UpdatesSection


class SettingsPage(QWidget):
    """Non-scrollable Settings page matching the compact 2-column Windows layout."""

    settings_applied = Signal()
    nav_toggle_requested = Signal()

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._muted_labels: list[QLabel] = []
        self._section_headers: list[QLabel] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Header
        header = QHBoxLayout()
        self.nav_toggle_btn = QPushButton("☰")
        self.nav_toggle_btn.setObjectName("NavToggleButton")
        self.nav_toggle_btn.setFixedSize(30, 28)
        self.nav_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav_toggle_btn.setToolTip("Hide navigation menu")
        self.nav_toggle_btn.clicked.connect(self.nav_toggle_requested.emit)
        header.addWidget(self.nav_toggle_btn)
        header.addSpacing(6)

        h1 = QLabel("Settings")
        h1.setStyleSheet("font-size: 20px; font-weight: 700;")
        sub = QLabel("Windows startup, monitoring preferences, units, and GitHub Releases updates")
        self._muted_labels.append(sub)
        header.addWidget(h1)
        header.addSpacing(8)
        header.addWidget(sub)
        header.addStretch(1)
        root.addLayout(header)

        # 2-column body
        cols = QHBoxLayout()
        cols.setSpacing(12)

        left_col = QVBoxLayout()
        left_col.setSpacing(12)
        left_col.addWidget(self._build_startup_card())
        left_col.addWidget(self._build_monitoring_card(), 1)

        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        self.updates_section = UpdatesSection(
            installed_version=controller.version,
            auto_check=bool(controller.settings.get("auto_check_updates", True)),
            update_channel=str(controller.settings.get("update_channel", "stable")),
        )
        self.updates_section.auto_check_toggled.connect(
            lambda val: self._update_setting("auto_check_updates", val)
        )
        self.updates_section.channel_changed.connect(controller.update_manager.set_channel)
        self.updates_section.check_requested.connect(controller.update_manager.check_for_updates)
        self.updates_section.download_requested.connect(controller.update_manager.start_download)
        self.updates_section.cancel_requested.connect(controller.update_manager.cancel_download)
        self.updates_section.install_requested.connect(controller.install_verified_update)

        right_col.addWidget(self.updates_section, 1)
        right_col.addWidget(self._build_logs_card())
        right_col.addWidget(self._build_reset_card())

        cols.addLayout(left_col, 7)
        cols.addLayout(right_col, 5)
        root.addLayout(cols, 1)

        self.apply_theme(ThemeMode.LIGHT)
        self._load_from_settings()

    def apply_theme(self, mode: ThemeMode) -> None:
        p = get_palette(mode)
        for lbl in self._muted_labels:
            lbl.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        for hdr in self._section_headers:
            hdr.setStyleSheet(f"font-size: 13px; font-weight: 600; padding-bottom: 4px; border-bottom: 1px solid {p['border']};")
        self.updates_section.apply_theme(mode)

    def _build_startup_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        title = QLabel("Startup & Window Behavior")
        self._section_headers.append(title)
        lay.addWidget(title)

        self.cb_startup = QCheckBox("Launch VEGA when Windows starts")
        self.cb_minimized = QCheckBox("Start minimized")
        self.cb_tray = QCheckBox("Minimize to system tray on close")

        self.cb_startup.toggled.connect(self._on_startup_changed)
        self.cb_minimized.toggled.connect(self._on_startup_changed)
        self.cb_tray.toggled.connect(lambda v: self._update_setting("minimize_to_tray", v))

        lay.addWidget(self.cb_startup)
        lay.addWidget(self.cb_minimized)
        lay.addWidget(self.cb_tray)

        page_row = QHBoxLayout()
        page_row.addWidget(QLabel("Default startup page"))
        page_row.addStretch(1)
        self.combo_page = QComboBox()
        self.combo_page.addItems(["Overview", "Network Details", "Settings"])
        self.combo_page.currentTextChanged.connect(
            lambda txt: self._update_setting("default_page", txt.lower().replace(" ", "_"))
        )
        page_row.addWidget(self.combo_page)
        lay.addLayout(page_row)
        return card

    def _build_monitoring_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        title = QLabel("Monitoring, Units & Retention")
        self._section_headers.append(title)
        lay.addWidget(title)

        # Refresh interval
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Refresh interval"))
        r1.addStretch(1)
        self.combo_interval = QComboBox()
        self.combo_interval.addItem("0.5 seconds", 500)
        self.combo_interval.addItem("1.0 second", 1000)
        self.combo_interval.addItem("2.0 seconds", 2000)
        self.combo_interval.addItem("5.0 seconds", 5000)
        self.combo_interval.currentIndexChanged.connect(self._on_interval_changed)
        r1.addWidget(self.combo_interval)
        lay.addLayout(r1)

        # Speed units
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Speed measurement units"))
        r2.addStretch(1)
        self.combo_speed = QComboBox()
        self.combo_speed.addItems(["Mbps", "MB/s"])
        self.combo_speed.currentTextChanged.connect(lambda v: self._update_setting("speed_unit", v))
        r2.addWidget(self.combo_speed)
        lay.addLayout(r2)

        # Data units
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("Data display units"))
        r3.addStretch(1)
        self.combo_data = QComboBox()
        self.combo_data.addItems(["GB", "MB"])
        self.combo_data.currentTextChanged.connect(lambda v: self._update_setting("data_unit", v))
        r3.addWidget(self.combo_data)
        lay.addLayout(r3)

        # Retention
        r4 = QHBoxLayout()
        r4.addWidget(QLabel("Historical data retention"))
        r4.addStretch(1)
        self.combo_retention = QComboBox()
        self.combo_retention.addItem("7 days", 7)
        self.combo_retention.addItem("30 days", 30)
        self.combo_retention.addItem("90 days", 90)
        self.combo_retention.addItem("Unlimited", 0)
        self.combo_retention.currentIndexChanged.connect(
            lambda _: self._update_setting("retention_days", self.combo_retention.currentData())
        )
        r4.addWidget(self.combo_retention)
        lay.addLayout(r4)
        lay.addStretch(1)
        return card

    def _build_logs_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        left = QVBoxLayout()
        t = QLabel("Diagnostics & Logs")
        t.setStyleSheet("font-size: 13px; font-weight: 600;")
        s = QLabel("Local engine events and update history")
        self._muted_labels.append(s)
        left.addWidget(t)
        left.addWidget(s)
        lay.addLayout(left, 1)

        btn = QPushButton("Open Logs")
        btn.setObjectName("SecondaryButton")
        btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.controller.log_path.parent))))
        lay.addWidget(btn)
        return card

    def _build_reset_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        left = QVBoxLayout()
        t = QLabel("Reset Settings")
        t.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.reset_lbl = QLabel("Restore factory defaults")
        self._muted_labels.append(self.reset_lbl)
        left.addWidget(t)
        left.addWidget(self.reset_lbl)
        lay.addLayout(left, 1)

        btn = QPushButton("Reset")
        btn.setObjectName("DangerButton")
        btn.clicked.connect(self._on_reset)
        lay.addWidget(btn)
        return card

    def _load_from_settings(self) -> None:
        s = self.controller.settings
        for widget in (
            self.cb_startup,
            self.cb_minimized,
            self.cb_tray,
            self.combo_page,
            self.combo_interval,
            self.combo_speed,
            self.combo_data,
            self.combo_retention,
        ):
            widget.blockSignals(True)

        self.cb_startup.setChecked(bool(s.get("launch_on_startup", False)))
        self.cb_minimized.setChecked(bool(s.get("start_minimized", False)))
        self.cb_tray.setChecked(bool(s.get("minimize_to_tray", True)))

        page_map = {"overview": "Overview", "network_details": "Network Details", "settings": "Settings"}
        self.combo_page.setCurrentText(page_map.get(str(s.get("default_page", "overview")), "Overview"))

        idx_int = self.combo_interval.findData(int(s.get("refresh_interval_ms", 1000)))
        if idx_int >= 0:
            self.combo_interval.setCurrentIndex(idx_int)

        self.combo_speed.setCurrentText(str(s.get("speed_unit", "Mbps")))
        self.combo_data.setCurrentText(str(s.get("data_unit", "GB")))

        idx_ret = self.combo_retention.findData(int(s.get("retention_days", 30)))
        if idx_ret >= 0:
            self.combo_retention.setCurrentIndex(idx_ret)

        for widget in (
            self.cb_startup,
            self.cb_minimized,
            self.cb_tray,
            self.combo_page,
            self.combo_interval,
            self.combo_speed,
            self.combo_data,
            self.combo_retention,
        ):
            widget.blockSignals(False)

    def _update_setting(self, key: str, value) -> None:
        self.controller.settings.set(key, value)
        self.settings_applied.emit()

    def _on_startup_changed(self) -> None:
        self.controller.settings.set("launch_on_startup", self.cb_startup.isChecked())
        self.controller.settings.set("start_minimized", self.cb_minimized.isChecked())
        self.controller.apply_startup_setting()

    def _on_interval_changed(self) -> None:
        ms = int(self.combo_interval.currentData())
        self.controller.settings.set("refresh_interval_ms", ms)
        self.controller.engine.set_interval_ms(ms)
        self.settings_applied.emit()

    def _on_reset(self) -> None:
        self.controller.settings.reset_defaults()
        self._load_from_settings()
        self.updates_section.set_channel(str(self.controller.settings.get("update_channel", "stable")))
        self.controller.update_manager.set_channel("stable", trigger_check=False)
        self.controller.apply_startup_setting()
        self.controller.engine.set_interval_ms(int(self.controller.settings.get("refresh_interval_ms", 1000)))
        self.reset_lbl.setText("Defaults restored")
        self.settings_applied.emit()
