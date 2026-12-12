from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.core.update_manager import UpdateState, UpdateStatusSnapshot
from src.system.theme_detector import ThemeMode
from src.ui.theme import get_palette


class UpdatesSection(QFrame):
    """Dedicated Updates & Version card inside Settings."""

    auto_check_toggled = Signal(bool)
    channel_changed = Signal(str)
    check_requested = Signal()
    download_requested = Signal()
    cancel_requested = Signal()
    install_requested = Signal(object)

    def __init__(
        self,
        installed_version: str,
        auto_check: bool,
        update_channel: str = "stable",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._verified_installer: Path | None = None
        self._theme = ThemeMode.LIGHT
        self._last_snap: UpdateStatusSnapshot | None = None
        self._meta_keys: list[QLabel] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        title = QLabel("Updates & Version")
        title.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.ver_tag = QLabel(f"v{installed_version} (x64)")
        hdr.addWidget(title)
        hdr.addStretch(1)
        hdr.addWidget(self.ver_tag)
        lay.addLayout(hdr)

        self.auto_check_cb = QCheckBox("Check GitHub Releases automatically on startup")
        self.auto_check_cb.setChecked(auto_check)
        self.auto_check_cb.toggled.connect(self.auto_check_toggled.emit)
        lay.addWidget(self.auto_check_cb)

        channel_row = QHBoxLayout()
        channel_row.addWidget(QLabel("Update channel"))
        channel_row.addStretch(1)
        self.channel_combo = QComboBox()
        self.channel_combo.addItem("Stable", "stable")
        self.channel_combo.addItem("Developer (Beta)", "developer")
        self.set_channel(update_channel)
        self.channel_combo.currentIndexChanged.connect(
            lambda _idx: self.channel_changed.emit(str(self.channel_combo.currentData()))
        )
        channel_row.addWidget(self.channel_combo)
        lay.addLayout(channel_row)

        self.channel_note_lbl = QLabel(
            "Stable receives official releases only. Developer (Beta) includes pre-releases with experimental features."
        )
        self.channel_note_lbl.setWordWrap(True)
        lay.addWidget(self.channel_note_lbl)

        meta = QFrame()
        meta.setObjectName("SubCard")
        m_lay = QVBoxLayout(meta)
        m_lay.setContentsMargins(10, 8, 10, 8)
        m_lay.setSpacing(4)
        self.installed_lbl = self._meta_row(m_lay, "Installed version", installed_version)
        self.latest_lbl = self._meta_row(m_lay, "Latest detected", installed_version)
        self.checked_lbl = self._meta_row(m_lay, "Last checked", "Never")
        lay.addWidget(meta)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        lay.addWidget(self.progress_bar)

        self.detail_lbl = QLabel("")
        self.detail_lbl.setWordWrap(True)
        self.detail_lbl.setVisible(False)
        lay.addWidget(self.detail_lbl)

        self.notes_box = QTextEdit()
        self.notes_box.setReadOnly(True)
        self.notes_box.setMaximumHeight(68)
        self.notes_box.setVisible(False)
        lay.addWidget(self.notes_box)

        footer = QHBoxLayout()
        self.status_lbl = QLabel("Up to date")
        footer.addWidget(self.status_lbl, 1)

        self.action_btn = QPushButton("Check for Updates")
        self.action_btn.setObjectName("PrimaryButton")
        self.action_btn.clicked.connect(self._on_action_clicked)
        footer.addWidget(self.action_btn)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("SecondaryButton")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        footer.addWidget(self.cancel_btn)

        lay.addLayout(footer)
        self._state = UpdateState.UP_TO_DATE
        self.apply_theme(ThemeMode.LIGHT)

    def set_channel(self, channel: str) -> None:
        normalized = "developer" if str(channel).strip().lower() == "developer" else "stable"
        self.channel_combo.blockSignals(True)
        idx = self.channel_combo.findData(normalized)
        if idx >= 0:
            self.channel_combo.setCurrentIndex(idx)
        self.channel_combo.blockSignals(False)

    def _meta_row(self, parent_layout: QVBoxLayout, label: str, value: str) -> QLabel:
        row = QHBoxLayout()
        k = QLabel(label)
        self._meta_keys.append(k)
        v = QLabel(value)
        v.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; font-weight: 600;")
        row.addWidget(k)
        row.addStretch(1)
        row.addWidget(v)
        parent_layout.addLayout(row)
        return v

    def apply_theme(self, mode: ThemeMode) -> None:
        self._theme = mode
        p = get_palette(mode)
        self.ver_tag.setStyleSheet(f"font-family: Consolas, monospace; font-size: 11px; color: {p['text_muted']};")
        self.channel_note_lbl.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        self.detail_lbl.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        for k in self._meta_keys:
            k.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        self.notes_box.setStyleSheet(
            f"background-color: {p['surface_low']}; border: 1px solid {p['border']}; border-radius: 6px;"
            f"font-size: 11px; color: {p['text']}; padding: 4px;"
        )
        if self._last_snap is not None:
            self.apply_snapshot(self._last_snap)
        else:
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['secondary']};")

    def _on_action_clicked(self) -> None:
        if self._state == UpdateState.UPDATE_AVAILABLE:
            self.download_requested.emit()
        elif self._state == UpdateState.READY_TO_INSTALL and self._verified_installer is not None:
            self.install_requested.emit(self._verified_installer)
        else:
            self.check_requested.emit()

    def apply_snapshot(self, snap: UpdateStatusSnapshot) -> None:
        self._last_snap = snap
        self._state = snap.state
        self._verified_installer = snap.installer_path
        p = get_palette(self._theme)

        self.installed_lbl.setText(snap.installed_version)
        self.latest_lbl.setText(snap.latest_version or "Unavailable")
        self.checked_lbl.setText(snap.last_checked or "Never")

        busy = snap.state in (
            UpdateState.CHECKING,
            UpdateState.DOWNLOADING,
            UpdateState.VERIFYING,
            UpdateState.INSTALLING,
        )
        self.channel_combo.setEnabled(not busy)

        self.progress_bar.setVisible(snap.state == UpdateState.DOWNLOADING)
        self.cancel_btn.setVisible(snap.state == UpdateState.DOWNLOADING)
        self.detail_lbl.setVisible(False)
        self.notes_box.setVisible(False)

        if snap.state == UpdateState.CHECKING:
            self.status_lbl.setText("Checking...")
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['text_muted']};")
            self.action_btn.setEnabled(False)
            self.action_btn.setText("Checking...")
        elif snap.state == UpdateState.UPDATE_AVAILABLE and snap.release:
            prefix = "Developer beta" if snap.release.prerelease else "Update"
            self.status_lbl.setText(f"{prefix} v{snap.release.version} available")
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['primary']};")
            self.action_btn.setEnabled(True)
            self.action_btn.setText("Update Now")
            asset = snap.release.find_installer_asset()
            size_mb = f"{asset.size / (1024 * 1024):.1f} MB" if asset and asset.size else "Unknown size"
            self.detail_lbl.setText(f"Published: {snap.release.published_at[:10]} · Installer: {size_mb}")
            self.detail_lbl.setVisible(True)
            if snap.release.body.strip():
                self.notes_box.setPlainText(snap.release.body.strip())
                self.notes_box.setVisible(True)
        elif snap.state == UpdateState.DOWNLOADING and snap.progress:
            prog = snap.progress
            self.progress_bar.setValue(int(prog.percent))
            speed_mb = prog.speed_bps / (1024 * 1024)
            eta = f"{int(prog.eta_seconds)}s left" if prog.eta_seconds is not None else ""
            self.status_lbl.setText(f"Downloading {prog.percent:.0f}%")
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['primary']};")
            self.detail_lbl.setText(
                f"{prog.downloaded_bytes / (1024 * 1024):.1f} / {prog.total_bytes / (1024 * 1024):.1f} MB · {speed_mb:.1f} MB/s {eta}"
            )
            self.detail_lbl.setVisible(True)
            self.action_btn.setEnabled(False)
            self.action_btn.setText("Downloading...")
        elif snap.state == UpdateState.VERIFYING:
            self.status_lbl.setText("Verifying integrity...")
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['primary']};")
            self.action_btn.setEnabled(False)
            self.action_btn.setText("Verifying...")
        elif snap.state == UpdateState.READY_TO_INSTALL:
            self.status_lbl.setText("Verified & ready")
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['secondary']};")
            self.action_btn.setEnabled(True)
            self.action_btn.setText("Install Update")
            if snap.release and snap.release.body.strip():
                self.notes_box.setPlainText(snap.release.body.strip())
                self.notes_box.setVisible(True)
        elif snap.state == UpdateState.INSTALLING:
            self.status_lbl.setText("Installing update...")
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['primary']};")
            self.action_btn.setEnabled(False)
            self.action_btn.setText("Installing...")
        elif snap.state == UpdateState.FAILED:
            self.status_lbl.setText("Update failed")
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['error']};")
            self.detail_lbl.setText(snap.message)
            self.detail_lbl.setVisible(True)
            self.action_btn.setEnabled(True)
            self.action_btn.setText("Retry")
        else:
            self.status_lbl.setText("Up to date")
            self.status_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['secondary']};")
            self.action_btn.setEnabled(True)
            self.action_btn.setText("Check for Updates")
