from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.diagnostics import DiagnosticCheck
from src.core.network_details import UNAVAILABLE, AdapterInfo
from src.system.theme_detector import ThemeMode
from src.ui.theme import get_palette


def _fmt_speed_compact(bps: float) -> str:
    kbps = (max(0.0, bps) * 8.0) / 1_000.0
    if kbps < 1_000.0:
        return f"{kbps:.1f} Kbps"
    return f"{kbps / 1_000.0:.2f} Mbps"


class NetworkDetailsPage(QWidget):
    """Network Details page with multi-adapter inspector, live speeds, diagnostics, and connection history."""

    nav_toggle_requested = Signal()
    monitor_adapter_requested = Signal(str)  # "" means automatic selection
    run_diagnostics_requested = Signal()
    export_events_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._adapters: list[AdapterInfo] = []
        self._adapter_speeds: dict[str, tuple[float, float]] = {}
        self._selected_adapter_name: str | None = None
        self._public_ip = "Checking..."
        self._muted_labels: list[QLabel] = []
        self._section_headers: list[QLabel] = []
        self._copy_buttons: list[QPushButton] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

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

        h1 = QLabel("Network Details")
        h1.setStyleSheet("font-size: 20px; font-weight: 700;")
        sub = QLabel("Click any adapter row below to inspect its configuration")
        self._muted_labels.append(sub)
        header.addWidget(h1)
        header.addSpacing(8)
        header.addWidget(sub)
        header.addStretch(1)

        self.monitor_btn = QPushButton("Monitor Selected")
        self.monitor_btn.setObjectName("SecondaryButton")
        self.monitor_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.monitor_btn.clicked.connect(self._on_monitor_selected)

        self.auto_monitor_btn = QPushButton("Auto (Best)")
        self.auto_monitor_btn.setObjectName("SecondaryButton")
        self.auto_monitor_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_monitor_btn.clicked.connect(lambda: self.monitor_adapter_requested.emit(""))

        self.diagnostics_btn = QPushButton("Run Diagnostics")
        self.diagnostics_btn.setObjectName("PrimaryButton")
        self.diagnostics_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.diagnostics_btn.clicked.connect(self.run_diagnostics_requested.emit)

        self.export_events_btn = QPushButton("Export History CSV")
        self.export_events_btn.setObjectName("SecondaryButton")
        self.export_events_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_events_btn.clicked.connect(self.export_events_requested.emit)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setObjectName("SecondaryButton")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        header.addWidget(self.monitor_btn)
        header.addWidget(self.auto_monitor_btn)
        header.addWidget(self.diagnostics_btn)
        header.addWidget(self.export_events_btn)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        # Inspected Adapter Banner
        banner = QFrame()
        banner.setObjectName("Card")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(14, 10, 14, 10)
        b_left = QVBoxLayout()
        b_title_row = QHBoxLayout()
        self.banner_name = QLabel("Detecting adapters...")
        self.banner_name.setStyleSheet("font-size: 15px; font-weight: 700;")
        self.banner_type = QLabel("—")
        self.banner_active = QLabel("Active Internet")
        b_title_row.addWidget(self.banner_name)
        b_title_row.addWidget(self.banner_type)
        b_title_row.addWidget(self.banner_active)
        b_title_row.addStretch(1)
        self.banner_desc = QLabel("—")
        self._muted_labels.append(self.banner_desc)
        b_left.addLayout(b_title_row)
        b_left.addWidget(self.banner_desc)

        b_lay.addLayout(b_left, 1)
        self.banner_speed = self._banner_stat(b_lay, "Link speed", UNAVAILABLE)
        self.banner_dhcp = self._banner_stat(b_lay, "DHCP", UNAVAILABLE)
        root.addWidget(banner)

        # Two-column specs
        specs_row = QHBoxLayout()
        specs_row.setSpacing(12)

        left_card = QFrame()
        left_card.setObjectName("Card")
        l_lay = QVBoxLayout(left_card)
        l_lay.setContentsMargins(14, 10, 14, 10)
        l_lay.setSpacing(4)
        l_hdr = QLabel("Addressing & Hardware")
        self._section_headers.append(l_hdr)
        l_lay.addWidget(l_hdr)
        self.prop_ipv4 = self._spec_row(l_lay, "Local IPv4", copyable=True)
        self.prop_ipv6 = self._spec_row(l_lay, "Local IPv6", copyable=True)
        self.prop_pubip = self._spec_row(l_lay, "Public IP (HTTPS)", copyable=True)
        self.prop_mac = self._spec_row(l_lay, "MAC address", copyable=True)
        self.prop_subnet = self._spec_row(l_lay, "Subnet / Prefix")

        right_card = QFrame()
        right_card.setObjectName("Card")
        r_lay = QVBoxLayout(right_card)
        r_lay.setContentsMargins(14, 10, 14, 10)
        r_lay.setSpacing(4)
        r_hdr = QLabel("Gateway, DNS & Link")
        self._section_headers.append(r_hdr)
        r_lay.addWidget(r_hdr)
        self.prop_gw = self._spec_row(r_lay, "Default gateway")
        self.prop_dns1 = self._spec_row(r_lay, "Primary DNS")
        self.prop_dns2 = self._spec_row(r_lay, "Secondary DNS")
        self.prop_dhcp = self._spec_row(r_lay, "DHCP status")
        self.prop_status = self._spec_row(r_lay, "Operational status")

        specs_row.addWidget(left_card, 1)
        specs_row.addWidget(right_card, 1)
        root.addLayout(specs_row)

        # Available Adapters Table
        table_card = QFrame()
        table_card.setObjectName("Card")
        t_lay = QVBoxLayout(table_card)
        t_lay.setContentsMargins(0, 8, 0, 0)
        t_lay.setSpacing(6)

        t_hdr = QHBoxLayout()
        t_hdr.setContentsMargins(14, 0, 14, 0)
        t_title = QLabel("Available Network Adapters")
        t_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.adapter_count = QLabel("0 adapters")
        self._muted_labels.append(self.adapter_count)
        t_hdr.addWidget(t_title)
        t_hdr.addStretch(1)
        t_hdr.addWidget(self.adapter_count)
        t_lay.addLayout(t_hdr)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Adapter", "Description", "Type", "Link Speed", "Live RX", "Live TX", "Status"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (2, 3, 4, 5, 6):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellClicked.connect(self._on_row_clicked)
        t_lay.addWidget(self.table, 1)
        root.addWidget(table_card, 1)

        # Diagnostics & Recent Events Summary Card
        diag_card = QFrame()
        diag_card.setObjectName("Card")
        d_lay = QHBoxLayout(diag_card)
        d_lay.setContentsMargins(14, 8, 14, 8)
        d_lay.setSpacing(16)

        self.diag_summary_lbl = QLabel("Diagnostics: Click 'Run Diagnostics' to test adapter, gateway, DNS, and internet.")
        self._muted_labels.append(self.diag_summary_lbl)
        self.events_summary_lbl = QLabel("Connection History: Monitoring active")
        self._muted_labels.append(self.events_summary_lbl)
        d_lay.addWidget(self.diag_summary_lbl, 1)
        d_lay.addWidget(self.events_summary_lbl, 1)
        root.addWidget(diag_card)

        self.apply_theme(ThemeMode.LIGHT)

    def apply_theme(self, mode: ThemeMode) -> None:
        p = get_palette(mode)
        for lbl in self._muted_labels:
            lbl.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        for hdr in self._section_headers:
            hdr.setStyleSheet(
                f"font-size: 13px; font-weight: 600; padding-bottom: 4px; border-bottom: 1px solid {p['border']};"
            )
        for btn in self._copy_buttons:
            btn.setStyleSheet(
                f"QPushButton {{ border: none; background: transparent; color: {p['primary']}; font-size: 10px; font-weight: 600; padding: 0 4px; }}"
                "QPushButton:hover { text-decoration: underline; }"
            )
        self.banner_type.setStyleSheet(
            f"background-color: {p['surface_mid']}; color: {p['text_muted']}; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )
        self.banner_active.setStyleSheet(
            f"background-color: {p['secondary_soft']}; color: {p['secondary_text']}; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )

    def _banner_stat(self, parent_layout: QHBoxLayout, label: str, val: str) -> QLabel:
        box = QVBoxLayout()
        k = QLabel(label)
        self._muted_labels.append(k)
        v = QLabel(val)
        v.setStyleSheet("font-family: Consolas, monospace; font-size: 12px; font-weight: 600;")
        box.addWidget(k)
        box.addWidget(v)
        parent_layout.addSpacing(18)
        parent_layout.addLayout(box)
        return v

    def _spec_row(self, parent_layout: QVBoxLayout, label: str, copyable: bool = False) -> QLabel:
        row = QHBoxLayout()
        k = QLabel(label)
        self._muted_labels.append(k)
        v = QLabel(UNAVAILABLE)
        v.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        row.addWidget(k)
        row.addStretch(1)
        row.addWidget(v)
        if copyable:
            btn = QPushButton("Copy")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda: QApplication.clipboard().setText(v.text()))
            self._copy_buttons.append(btn)
            row.addWidget(btn)
        parent_layout.addLayout(row)
        return v

    def _on_monitor_selected(self) -> None:
        if self._selected_adapter_name:
            self.monitor_adapter_requested.emit(self._selected_adapter_name)

    def set_adapters(self, adapters: list[AdapterInfo]) -> None:
        prev_name = self._selected_adapter_name
        self._adapters = adapters
        self.adapter_count.setText(f"{len(adapters)} adapters")
        self.table.setRowCount(len(adapters))
        target_row = 0
        for row_idx, ad in enumerate(adapters):
            if prev_name and ad.name == prev_name:
                target_row = row_idx
            speed_str = f"{ad.link_speed_mbps:,} Mbps" if ad.link_speed_mbps else UNAVAILABLE
            rx_bps, tx_bps = self._adapter_speeds.get(ad.name, (0.0, 0.0))
            self.table.setItem(row_idx, 0, QTableWidgetItem(ad.name))
            self.table.setItem(row_idx, 1, QTableWidgetItem(ad.description))
            self.table.setItem(row_idx, 2, QTableWidgetItem(ad.adapter_type))
            self.table.setItem(row_idx, 3, QTableWidgetItem(speed_str))
            self.table.setItem(row_idx, 4, QTableWidgetItem(_fmt_speed_compact(rx_bps)))
            self.table.setItem(row_idx, 5, QTableWidgetItem(_fmt_speed_compact(tx_bps)))
            self.table.setItem(row_idx, 6, QTableWidgetItem(ad.status))
        if adapters:
            self.table.selectRow(target_row)
            self._show_adapter(adapters[target_row])

    def update_adapter_speeds(self, adapter_speeds: dict[str, tuple[float, float]]) -> None:
        self._adapter_speeds = adapter_speeds or {}
        for row_idx, ad in enumerate(self._adapters):
            rx_bps, tx_bps = self._adapter_speeds.get(ad.name, (0.0, 0.0))
            self.table.setItem(row_idx, 4, QTableWidgetItem(_fmt_speed_compact(rx_bps)))
            self.table.setItem(row_idx, 5, QTableWidgetItem(_fmt_speed_compact(tx_bps)))

    def set_diagnostics_results(self, checks: list[DiagnosticCheck]) -> None:
        if not checks:
            self.diag_summary_lbl.setText("Diagnostics: No results returned.")
            return
        parts = [f"{c.name}: {c.status}" for c in checks]
        self.diag_summary_lbl.setText("Diagnostics — " + " | ".join(parts))
        self.diag_summary_lbl.setToolTip("\n".join(f"[{c.status}] {c.name}: {c.detail}" for c in checks))

    def set_recent_events(self, events: list[dict]) -> None:
        if not events:
            self.events_summary_lbl.setText("Connection History: No state changes recorded yet.")
            return
        latest = events[0]
        ts_str = datetime.fromtimestamp(float(latest["ts"])).strftime("%H:%M:%S")
        self.events_summary_lbl.setText(
            f"Latest Event ({ts_str}): {latest['event_type']} · {latest['adapter_name']}"
        )
        self.events_summary_lbl.setToolTip(
            "\n".join(
                f"{datetime.fromtimestamp(float(e['ts'])).strftime('%Y-%m-%d %H:%M:%S')} [{e['event_type']}] {e['adapter_name']}: {e['detail']}"
                for e in events[:10]
            )
        )

    def set_public_ip(self, ip: str, ok: bool) -> None:
        self._public_ip = ip
        self.prop_pubip.setText(ip)

    def _on_row_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._adapters):
            self._show_adapter(self._adapters[row])

    def _show_adapter(self, ad: AdapterInfo) -> None:
        self._selected_adapter_name = ad.name
        self.banner_name.setText(ad.name)
        self.banner_type.setText(ad.adapter_type)
        self.banner_active.setVisible(ad.is_active_internet)
        self.banner_desc.setText(ad.description)
        self.banner_desc.setToolTip(ad.description)
        self.banner_speed.setText(f"{ad.link_speed_mbps:,} Mbps" if ad.link_speed_mbps else UNAVAILABLE)
        self.banner_dhcp.setText(ad.dhcp_status)

        self.prop_ipv4.setText(ad.ipv4_address)
        self.prop_ipv6.setText(ad.ipv6_address)
        self.prop_ipv6.setToolTip(ad.ipv6_address)
        self.prop_pubip.setText(self._public_ip)
        self.prop_mac.setText(ad.mac_address)
        subnet = f"{ad.subnet_mask} ({ad.prefix_length})" if ad.prefix_length else ad.subnet_mask
        self.prop_subnet.setText(subnet)
        self.prop_gw.setText(ad.default_gateway)
        self.prop_dns1.setText(ad.primary_dns)
        self.prop_dns2.setText(ad.secondary_dns)
        self.prop_dhcp.setText(ad.dhcp_status)
        self.prop_status.setText(ad.status)
