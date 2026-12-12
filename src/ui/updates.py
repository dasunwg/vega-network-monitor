from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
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


class UpdatesSection(QFrame):
    """Dedicated Updates & Version card inside Settings."""

    auto_check_toggled = Signal(bool)
    check_requested = Signal()
    download_requested = Signal()
    cancel_requested = Signal()
    install_requested = Signal(object)

    def __init__(self, installed_version: str, auto_check: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._verified_installer: Path | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        title = QLabel("Updates & Version")
        title.setStyleSheet("font-size: 13px; font-weight: 600;")
        ver_tag = QLabel(f"v{installed_version} (x64)")
        ver_tag.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; color: #464554;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        hdr.addWidget(ver_tag)
        lay.addLayout(hdr)

        self.auto_check_cb = QCheckBox("Check GitHub Releases automatically on startup")
        self.auto_check_cb.setChecked(auto_check)
        self.auto_check_cb.toggled.connect(self.auto_check_toggled.emit)
        lay.addWidget(self.auto_check_cb)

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
        self.detail_lbl.setStyleSheet("font-size: 11px; color: #464554;")
        self.detail_lbl.setVisible(False)
        lay.addWidget(self.detail_lbl)

        self.notes_box = QTextEdit()
        self.notes_box.setReadOnly(True)
        self.notes_box.setMaximumHeight(68)
        self.notes_box.setStyleSheet(
            "background-color: #EDF1F7; border: 1px solid #D0D5E0; border-radius: 6px;"
            "font-size: 11px; color: #1B1B23; padding: 4px;"
        )
        self.notes_box.setVisible(False)
        lay.addWidget(self.notes_box)

        footer = QHBoxLayout()
        self.status_lbl = QLabel("Up to date")
        self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #006C4E;")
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

    def _meta_row(self, parent_layout: QVBoxLayout, label: str, value: str) -> QLabel:
        row = QHBoxLayout()
        k = QLabel(label)
        k.setStyleSheet("font-size: 11px; color: #464554;")
        v = QLabel(value)
        v.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; font-weight: 600;")
        row.addWidget(k)
        row.addStretch(1)
        row.addWidget(v)
        parent_layout.addLayout(row)
        return v

    def _on_action_clicked(self) -> None:
        if self._state == UpdateState.UPDATE_AVAILABLE:
            self.download_requested.emit()
        elif self._state == UpdateState.READY_TO_INSTALL and self._verified_installer is not None:
            self.install_requested.emit(self._verified_installer)
        else:
            self.check_requested.emit()

    def apply_snapshot(self, snap: UpdateStatusSnapshot) -> None:
        self._state = snap.state
        self._verified_installer = snap.installer_path
        self.installed_lbl.setText(snap.installed_version)
        self.latest_lbl.setText(snap.latest_version or "Unavailable")
        self.checked_lbl.setText(snap.last_checked or "Never")

        self.progress_bar.setVisible(snap.state == UpdateState.DOWNLOADING)
        self.cancel_btn.setVisible(snap.state == UpdateState.DOWNLOADING)
        self.detail_lbl.setVisible(False)
        self.notes_box.setVisible(False)

        if snap.state == UpdateState.CHECKING:
            self.status_lbl.setText("Checking...")
            self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #464554;")
            self.action_btn.setEnabled(False)
            self.action_btn.setText("Checking...")
        elif snap.state == UpdateState.UPDATE_AVAILABLE and snap.release:
            self.status_lbl.setText(f"Update v{snap.release.version} available")
            self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #2A14B4;")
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
            p = snap.progress
            self.progress_bar.setValue(int(p.percent))
            speed_mb = p.speed_bps / (1024 * 1024)
            eta = f"{int(p.eta_seconds)}s left" if p.eta_seconds is not None else ""
            self.status_lbl.setText(f"Downloading {p.percent:.0f}%")
            self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #2A14B4;")
            self.detail_lbl.setText(
                f"{p.downloaded_bytes / (1024 * 1024):.1f} / {p.total_bytes / (1024 * 1024):.1f} MB · {speed_mb:.1f} MB/s {eta}"
            )
            self.detail_lbl.setVisible(True)
            self.action_btn.setEnabled(False)
            self.action_btn.setText("Downloading...")
        elif snap.state == UpdateState.VERIFYING:
            self.status_lbl.setText("Verifying integrity...")
            self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #2A14B4;")
            self.action_btn.setEnabled(False)
            self.action_btn.setText("Verifying...")
        elif snap.state == UpdateState.READY_TO_INSTALL:
            self.status_lbl.setText("Verified & ready")
            self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #006C4E;")
            self.action_btn.setEnabled(True)
            self.action_btn.setText("Install Update")
            if snap.release and snap.release.body.strip():
                self.notes_box.setPlainText(snap.release.body.strip())
                self.notes_box.setVisible(True)
        elif snap.state == UpdateState.INSTALLING:
            self.status_lbl.setText("Installing update...")
            self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #2A14B4;")
            self.action_btn.setEnabled(False)
            self.action_btn.setText("Installing...")
        elif snap.state == UpdateState.FAILED:
            self.status_lbl.setText("Update failed")
            self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #BA1A1A;")
            self.detail_lbl.setText(snap.message)
            self.detail_lbl.setVisible(True)
            self.action_btn.setEnabled(True)
            self.action_btn.setText("Retry")
        else:
            self.status_lbl.setText("Up to date")
            self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #006C4E;")
            self.action_btn.setEnabled(True)
            self.action_btn.setText("Check for Updates")
