from __future__ import annotations

from collections import deque

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.diagnostics import OutageStatus
from src.core.network_engine import TelemetrySnapshot
from src.system.theme_detector import ThemeMode
from src.ui.theme import get_palette


def format_bytes(num_bytes: int, preferred_unit: str = "GB") -> str:
    mb = num_bytes / (1024 * 1024)
    if preferred_unit == "MB" or mb < 1024:
        return f"{mb:,.1f} MB"
    gb = mb / 1024
    return f"{gb:,.2f} GB"


def format_uptime(seconds: int) -> str:
    d, rem = divmod(max(0, seconds), 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return f"{d:02d}d {h:02d}h {m:02d}m {s:02d}s"


def format_bit_speed(bytes_per_sec: float, current_unit: str = "Mbps") -> tuple[str, str]:
    """Formats bytes/sec as Kbps or Mbps with hysteresis to avoid unit flickering."""
    kbps = (max(0.0, bytes_per_sec) * 8.0) / 1_000.0
    if current_unit == "Kbps":
        unit = "Mbps" if kbps >= 1_100.0 else "Kbps"
    else:
        unit = "Kbps" if 0.0 < kbps < 900.0 else "Mbps"

    if unit == "Kbps":
        return f"{kbps:.1f} Kbps", unit
    return f"{kbps / 1_000.0:.1f} Mbps", unit


class OverviewPage(QWidget):
    """Non-scrollable primary monitoring dashboard with live PyQtGraph chart."""

    inspect_requested = Signal()
    nav_toggle_requested = Signal()
    export_csv_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = ThemeMode.LIGHT
        self._connected_state: bool | None = None
        self._connected_type = ""
        self._outage_active = False
        self._last_badge_sig: tuple[bool | None, str, bool, ThemeMode] | None = None
        self._latest_snap: TelemetrySnapshot | None = None
        self._speed_unit = "Mbps"
        self._data_unit = "GB"
        self._dl_bit_unit = "Mbps"
        self._ul_bit_unit = "Mbps"
        self._window_points = 60
        self._dl_history: deque[float] = deque([0.0] * 60, maxlen=3600)
        self._ul_history: deque[float] = deque([0.0] * 60, maxlen=3600)
        self._x_axis = list(range(60))
        self._muted_labels: list[QLabel] = []
        self._muted_small_labels: list[QLabel] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Header row
        header = QHBoxLayout()
        self.nav_toggle_btn = QPushButton("☰")
        self.nav_toggle_btn.setObjectName("NavToggleButton")
        self.nav_toggle_btn.setFixedSize(30, 28)
        self.nav_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav_toggle_btn.setToolTip("Hide navigation menu")
        self.nav_toggle_btn.clicked.connect(self.nav_toggle_requested.emit)
        header.addWidget(self.nav_toggle_btn)
        header.addSpacing(6)

        title_box = QHBoxLayout()
        title_box.setSpacing(10)
        h1 = QLabel("Overview")
        h1.setStyleSheet("font-size: 20px; font-weight: 700;")
        sub = QLabel("Real-time throughput, session usage, and active interface telemetry")
        self._muted_labels.append(sub)
        title_box.addWidget(h1)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch(1)

        self.status_badge = QLabel("● Connected")
        self.interval_badge = QLabel("Auto-refresh 1.0s")
        header.addWidget(self.status_badge)
        header.addWidget(self.interval_badge)
        root.addLayout(header)

        # Top row: 3 cards
        top_grid = QHBoxLayout()
        top_grid.setSpacing(12)

        self.dl_primary, self.dl_secondary, self.dl_sess_lbl, self.dl_tot_lbl, self.dl_tag, dl_card = self._build_speed_card(
            "Download Speed", "RX"
        )
        self.ul_primary, self.ul_secondary, self.ul_sess_lbl, self.ul_tot_lbl, self.ul_tag, ul_card = self._build_speed_card(
            "Upload Speed", "TX"
        )
        conn_card = self._build_connection_card()

        top_grid.addWidget(dl_card, 1)
        top_grid.addWidget(ul_card, 1)
        top_grid.addWidget(conn_card, 1)
        root.addLayout(top_grid)

        # Middle row: Live Bandwidth Graph
        chart_card = QFrame()
        chart_card.setObjectName("Card")
        chart_layout = QVBoxLayout(chart_card)
        chart_layout.setContentsMargins(14, 12, 14, 12)
        chart_layout.setSpacing(8)

        chart_hdr = QHBoxLayout()
        chart_title = QLabel("Live Bandwidth History")
        chart_title.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.chart_sub = QLabel("60-second throughput window")
        self._muted_labels.append(self.chart_sub)
        chart_hdr.addWidget(chart_title)
        chart_hdr.addWidget(self.chart_sub)
        chart_hdr.addStretch(1)

        self.range_combo = QComboBox()
        self.range_combo.addItem("1 min", 60)
        self.range_combo.addItem("5 min", 300)
        self.range_combo.addItem("15 min", 900)
        self.range_combo.addItem("1 hour", 3600)
        self.range_combo.currentIndexChanged.connect(self._on_range_changed)

        self.export_btn = QPushButton("Export CSV")
        self.export_btn.setObjectName("SecondaryButton")
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.clicked.connect(self.export_csv_requested.emit)

        self.dl_leg = QLabel("■ Download")
        self.ul_leg = QLabel("■ Upload")
        chart_hdr.addWidget(self.range_combo)
        chart_hdr.addWidget(self.export_btn)
        chart_hdr.addSpacing(6)
        chart_hdr.addWidget(self.dl_leg)
        chart_hdr.addWidget(self.ul_leg)
        chart_layout.addLayout(chart_hdr)

        self.plot = pg.PlotWidget()
        self.plot.showGrid(x=False, y=True, alpha=0.35)
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.hideButtons()
        self.plot.setLabel("left", "Mbps")
        self._update_x_ticks()
        self.dl_curve = self.plot.plot(pen=pg.mkPen("#2A14B4", width=2.2), fillLevel=0, brush=(67, 56, 202, 36))
        self.ul_curve = self.plot.plot(pen=pg.mkPen("#006C4E", width=2.0), fillLevel=0, brush=(0, 108, 78, 28))
        chart_layout.addWidget(self.plot, 1)
        root.addWidget(chart_card, 1)

        # Bottom row: Session & Total Data Summary
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(12)
        self.sess_dl_box, self.sess_ul_box, sess_card = self._build_summary_card(
            "Current Transfer Session", "Since VEGA started"
        )
        self.tot_dl_box, self.tot_ul_box, tot_card = self._build_summary_card(
            "Total Data Monitored", "Cumulative across sessions"
        )
        bottom_row.addWidget(sess_card, 1)
        bottom_row.addWidget(tot_card, 1)
        root.addLayout(bottom_row)

        self.apply_theme(ThemeMode.LIGHT)

    def _build_speed_card(self, title: str, tag: str):
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        t = QLabel(title)
        t.setStyleSheet("font-size: 13px; font-weight: 600;")
        tg = QLabel(tag)
        hdr.addWidget(t)
        hdr.addStretch(1)
        hdr.addWidget(tg)
        lay.addLayout(hdr)

        speed_row = QHBoxLayout()
        primary = QLabel("0.0 Mbps")
        primary.setStyleSheet("font-family: Consolas, monospace; font-size: 22px; font-weight: 700;")
        secondary = QLabel("0.00 MB/s")
        speed_row.addWidget(primary)
        speed_row.addStretch(1)
        speed_row.addWidget(secondary)
        lay.addLayout(speed_row)

        grid = QGridLayout()
        s_lbl = QLabel("Current session")
        t_lbl = QLabel("Total")
        self._muted_labels.extend([s_lbl, t_lbl])
        s_val = QLabel("0.0 MB")
        s_val.setStyleSheet("font-family: Consolas, monospace; font-size: 12px; font-weight: 600;")
        t_val = QLabel("0.0 MB")
        t_val.setStyleSheet("font-family: Consolas, monospace; font-size: 12px; font-weight: 600;")
        grid.addWidget(s_lbl, 0, 0)
        grid.addWidget(t_lbl, 0, 1)
        grid.addWidget(s_val, 1, 0)
        grid.addWidget(t_val, 1, 1)
        lay.addLayout(grid)
        return primary, secondary, s_val, t_val, tg, card

    def _build_connection_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(5)

        hdr = QHBoxLayout()
        t = QLabel("Active Connection")
        t.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.inspect_btn = QPushButton("Inspect")
        self.inspect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.inspect_btn.clicked.connect(self.inspect_requested.emit)
        hdr.addWidget(t)
        hdr.addStretch(1)
        hdr.addWidget(self.inspect_btn)
        lay.addLayout(hdr)

        self.conn_adapter = self._kv_row(lay, "Adapter", "Detecting...")
        self.conn_type = self._kv_row(lay, "Connection type", "—")
        self.conn_speed = self._kv_row(lay, "Link speed", "—")
        self.conn_latency = self._kv_row(lay, "Latency", "Checking...")
        self.conn_uptime = self._kv_row(lay, "Monitoring uptime", "00d 00h 00m 00s")
        return card

    def _kv_row(self, parent_layout: QVBoxLayout, key: str, default: str) -> QLabel:
        row = QHBoxLayout()
        k = QLabel(key)
        self._muted_labels.append(k)
        v = QLabel(default)
        v.setAlignment(Qt.AlignmentFlag.AlignRight)
        v.setStyleSheet("font-size: 12px; font-weight: 600;")
        row.addWidget(k)
        row.addStretch(1)
        row.addWidget(v)
        parent_layout.addLayout(row)
        return v

    def _build_summary_card(self, title: str, subtitle: str):
        card = QFrame()
        card.setObjectName("Card")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)

        left = QVBoxLayout()
        t = QLabel(title)
        t.setStyleSheet("font-size: 12px; font-weight: 600;")
        s = QLabel(subtitle)
        self._muted_labels.append(s)
        left.addWidget(t)
        left.addWidget(s)
        lay.addLayout(left)
        lay.addStretch(1)

        dl_box = QFrame()
        dl_box.setObjectName("SubCard")
        dl_l = QVBoxLayout(dl_box)
        dl_l.setContentsMargins(10, 6, 10, 6)
        dl_t = QLabel("Download")
        self._muted_small_labels.append(dl_t)
        dl_v = QLabel("0.0 MB")
        dl_l.addWidget(dl_t)
        dl_l.addWidget(dl_v)

        ul_box = QFrame()
        ul_box.setObjectName("SubCard")
        ul_l = QVBoxLayout(ul_box)
        ul_l.setContentsMargins(10, 6, 10, 6)
        ul_t = QLabel("Upload")
        self._muted_small_labels.append(ul_t)
        ul_v = QLabel("0.0 MB")
        ul_l.addWidget(ul_t)
        ul_l.addWidget(ul_v)

        lay.addWidget(dl_box)
        lay.addWidget(ul_box)
        return dl_v, ul_v, card

    def apply_theme(self, mode: ThemeMode) -> None:
        self._theme = mode
        p = get_palette(mode)

        for lbl in self._muted_labels:
            lbl.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        for lbl in self._muted_small_labels:
            lbl.setStyleSheet(f"font-size: 10px; color: {p['text_muted']};")

        self.interval_badge.setStyleSheet(
            f"background-color: {p['surface_mid']}; color: {p['text_muted']}; border-radius: 6px;"
            "padding: 3px 10px; font-size: 11px; font-weight: 600;"
        )
        self._last_badge_sig = None
        self._apply_status_badge_style()

        self.dl_tag.setStyleSheet(f"color: {p['primary']}; font-size: 11px; font-weight: 700;")
        self.ul_tag.setStyleSheet(f"color: {p['secondary']}; font-size: 11px; font-weight: 700;")
        self.dl_secondary.setStyleSheet(f"font-family: Consolas, monospace; font-size: 12px; color: {p['primary']};")
        self.ul_secondary.setStyleSheet(f"font-family: Consolas, monospace; font-size: 12px; color: {p['secondary']};")
        self.inspect_btn.setStyleSheet(
            f"border: none; background: transparent; color: {p['primary']}; font-size: 11px; font-weight: 600;"
        )
        self.dl_leg.setStyleSheet(f"color: {p['primary']}; font-size: 11px; font-weight: 600;")
        self.ul_leg.setStyleSheet(f"color: {p['secondary']}; font-size: 11px; font-weight: 600;")

        self.sess_dl_box.setStyleSheet(
            f"font-family: Consolas, monospace; font-size: 12px; font-weight: 700; color: {p['primary']};"
        )
        self.tot_dl_box.setStyleSheet(
            f"font-family: Consolas, monospace; font-size: 12px; font-weight: 700; color: {p['primary']};"
        )
        self.sess_ul_box.setStyleSheet(
            f"font-family: Consolas, monospace; font-size: 12px; font-weight: 700; color: {p['secondary']};"
        )
        self.tot_ul_box.setStyleSheet(
            f"font-family: Consolas, monospace; font-size: 12px; font-weight: 700; color: {p['secondary']};"
        )

        self.plot.setBackground(p["surface_low"])
        axis_pen = pg.mkPen(p["border"])
        for axis_name in ("left", "bottom"):
            axis = self.plot.getAxis(axis_name)
            axis.setPen(axis_pen)
            axis.setTextPen(p["text_muted"])

        dl_fill = (129, 140, 248, 42) if mode == ThemeMode.DARK else (67, 56, 202, 36)
        ul_fill = (52, 211, 153, 34) if mode == ThemeMode.DARK else (0, 108, 78, 28)
        self.dl_curve.setPen(pg.mkPen(p["primary"], width=2.2))
        self.dl_curve.setBrush(dl_fill)
        self.ul_curve.setPen(pg.mkPen(p["secondary"], width=2.0))
        self.ul_curve.setBrush(ul_fill)

    def _apply_status_badge_style(self) -> None:
        sig = (self._connected_state, self._connected_type, self._outage_active, self._theme)
        if sig == self._last_badge_sig:
            return
        self._last_badge_sig = sig
        p = get_palette(self._theme)
        if self._connected_state is False:
            self.status_badge.setText("● Disconnected")
            self.status_badge.setStyleSheet(
                f"background-color: {p['error_soft']}; color: {p['error_text']}; border-radius: 10px;"
                "padding: 3px 10px; font-size: 11px; font-weight: 600;"
            )
        elif self._outage_active:
            self.status_badge.setText("● Internet Outage")
            self.status_badge.setStyleSheet(
                f"background-color: {p['warning_soft']}; color: {p['warning']}; border-radius: 10px;"
                "padding: 3px 10px; font-size: 11px; font-weight: 600;"
            )
        else:
            if self._connected_state is True and self._connected_type:
                self.status_badge.setText(f"● Connected · {self._connected_type}")
            else:
                self.status_badge.setText("● Connected")
            self.status_badge.setStyleSheet(
                f"background-color: {p['secondary_soft']}; color: {p['secondary_text']}; border-radius: 10px;"
                "padding: 3px 10px; font-size: 11px; font-weight: 600;"
            )

    def _on_range_changed(self) -> None:
        points = self.range_combo.currentData()
        self._window_points = int(points) if points else 60
        labels = {60: "60-second throughput window", 300: "5-minute throughput window", 900: "15-minute throughput window", 3600: "1-hour throughput window"}
        self.chart_sub.setText(labels.get(self._window_points, f"{self._window_points}s window"))
        self._update_x_ticks()
        self._refresh_chart()

    def _update_x_ticks(self) -> None:
        n = self._window_points
        if n <= 60:
            ticks = [[(0, "-60s"), (15, "-45s"), (30, "-30s"), (45, "-15s"), (59, "Now")]]
        elif n == 300:
            ticks = [[(0, "-5m"), (75, "-3m45s"), (150, "-2m30s"), (225, "-1m15s"), (299, "Now")]]
        elif n == 900:
            ticks = [[(0, "-15m"), (225, "-11m"), (450, "-7m"), (675, "-3m"), (899, "Now")]]
        else:
            ticks = [[(0, "-60m"), (900, "-45m"), (1800, "-30m"), (2700, "-15m"), (3599, "Now")]]
        self.plot.getAxis("bottom").setTicks(ticks)

    def set_units(self, speed_unit: str, data_unit: str) -> None:
        self._speed_unit = speed_unit
        self._data_unit = data_unit
        self.plot.setLabel("left", "MB/s" if speed_unit == "MB/s" else "Mbps")
        self._refresh_chart()

    def _refresh_chart(self) -> None:
        factor = 1.0 / (1024 * 1024) if self._speed_unit == "MB/s" else 8.0 / 1_000_000
        dl_slice = list(self._dl_history)[-self._window_points :]
        ul_slice = list(self._ul_history)[-self._window_points :]
        if len(dl_slice) < self._window_points:
            pad = [0.0] * (self._window_points - len(dl_slice))
            dl_slice = pad + dl_slice
            ul_slice = pad + ul_slice
        n = len(dl_slice)
        if len(self._x_axis) != n:
            self._x_axis = list(range(n))
        self.dl_curve.setData(self._x_axis, [v * factor for v in dl_slice])
        self.ul_curve.setData(self._x_axis, [v * factor for v in ul_slice])

    def set_interval_label(self, interval_ms: int) -> None:
        self.interval_badge.setText(f"Auto-refresh {interval_ms / 1000:.1f}s")

    def update_outage_status(self, status: OutageStatus) -> None:
        self._outage_active = bool(status.outage_active)
        self.conn_latency.setText(status.summary)
        self._apply_status_badge_style()

    def refresh_from_latest(self) -> None:
        """Re-renders the latest cached snapshot when returning from tray or another tab."""
        if self._latest_snap is not None:
            self._render_snapshot(self._latest_snap)
        self._refresh_chart()

    def _render_snapshot(self, snap: TelemetrySnapshot) -> None:
        self._connected_state = bool(snap.connected)
        self._connected_type = snap.connection_type
        self._apply_status_badge_style()

        dl_bit_str, self._dl_bit_unit = format_bit_speed(snap.rx_bps, self._dl_bit_unit)
        ul_bit_str, self._ul_bit_unit = format_bit_speed(snap.tx_bps, self._ul_bit_unit)
        dl_mbs = snap.rx_bps / (1024 * 1024)
        ul_mbs = snap.tx_bps / (1024 * 1024)

        if self._speed_unit == "MB/s":
            self.dl_primary.setText(f"{dl_mbs:.2f} MB/s")
            self.dl_secondary.setText(dl_bit_str)
            self.ul_primary.setText(f"{ul_mbs:.2f} MB/s")
            self.ul_secondary.setText(ul_bit_str)
        else:
            self.dl_primary.setText(dl_bit_str)
            self.dl_secondary.setText(f"{dl_mbs:.2f} MB/s")
            self.ul_primary.setText(ul_bit_str)
            self.ul_secondary.setText(f"{ul_mbs:.2f} MB/s")

        sess_dl = format_bytes(snap.session_rx_bytes, self._data_unit)
        sess_ul = format_bytes(snap.session_tx_bytes, self._data_unit)
        tot_dl = format_bytes(snap.total_rx_bytes, self._data_unit)
        tot_ul = format_bytes(snap.total_tx_bytes, self._data_unit)

        self.dl_sess_lbl.setText(sess_dl)
        self.ul_sess_lbl.setText(sess_ul)
        self.dl_tot_lbl.setText(tot_dl)
        self.ul_tot_lbl.setText(tot_ul)
        self.sess_dl_box.setText(sess_dl)
        self.sess_ul_box.setText(sess_ul)
        self.tot_dl_box.setText(tot_dl)
        self.tot_ul_box.setText(tot_ul)

        self.conn_adapter.setText(snap.adapter_name)
        self.conn_type.setText(snap.connection_type)
        self.conn_speed.setText(f"{snap.link_speed_mbps:,} Mbps" if snap.link_speed_mbps else "Unavailable")
        self.conn_uptime.setText(format_uptime(snap.uptime_seconds))

    def update_telemetry(self, snap: TelemetrySnapshot, ui_visible: bool = True) -> None:
        self._latest_snap = snap
        self._dl_history.append(float(snap.rx_bps))
        self._ul_history.append(float(snap.tx_bps))

        if not ui_visible:
            return

        self._render_snapshot(snap)
        self._refresh_chart()
