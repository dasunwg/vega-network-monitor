from __future__ import annotations

import sys

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from src.core.update_manager import UpdateState, UpdateStatusSnapshot


class TitleBar(QFrame):
    """Minimal 36px custom Windows title bar with mini update status pill."""

    open_updates_requested = Signal()

    def __init__(self, window: QWidget, version: str) -> None:
        super().__init__(window)
        self._window = window
        self.setObjectName("TitleBar")
        self.setFixedHeight(36)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(8)

        badge = QLabel("V")
        badge.setFixedSize(20, 20)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            "background-color: #2A14B4; color: #FFFFFF; border-radius: 5px;"
            "font-weight: 700; font-size: 11px;"
        )
        title = QLabel("VEGA")
        title.setStyleSheet("font-weight: 700; font-size: 13px; color: #1B1B23;")
        ver_lbl = QLabel(f"v{version}")
        ver_lbl.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; color: #464554;")

        layout.addWidget(badge)
        layout.addWidget(title)
        layout.addWidget(ver_lbl)
        layout.addStretch(1)

        self.update_pill = QPushButton("● Up to date")
        self.update_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_pill.setToolTip("Click to open Updates in Settings")
        self.update_pill.clicked.connect(self.open_updates_requested.emit)
        self._style_pill("neutral")
        layout.addWidget(self.update_pill)

        self.min_btn = self._caption_button("—", "Minimize")
        self.max_btn = self._caption_button("□", "Maximize")
        self.close_btn = self._caption_button("✕", "Close", is_close=True)

        self.min_btn.clicked.connect(self._window.showMinimized)
        self.max_btn.clicked.connect(self._toggle_maximize)
        self.close_btn.clicked.connect(self._window.close)

        layout.addWidget(self.min_btn)
        layout.addWidget(self.max_btn)
        layout.addWidget(self.close_btn)

    def _caption_button(self, text: str, tooltip: str, is_close: bool = False) -> QPushButton:
        btn = QPushButton(text)
        btn.setFixedSize(42, 36)
        btn.setToolTip(tooltip)
        hover_bg = "#BA1A1A" if is_close else "#E6EBF2"
        hover_fg = "#FFFFFF" if is_close else "#1B1B23"
        btn.setStyleSheet(
            f"QPushButton {{ border: none; background: transparent; color: #464554; font-size: 12px; }}"
            f"QPushButton:hover {{ background-color: {hover_bg}; color: {hover_fg}; }}"
        )
        return btn

    def _style_pill(self, variant: str) -> None:
        styles = {
            "neutral": ("#EDF1F7", "#D0D5E0", "#464554"),
            "ok": ("#D1FAE5", "#A7F3D0", "#003827"),
            "update": ("#EEF2FF", "#C7D2FE", "#2A14B4"),
            "error": ("#FFDAD6", "#F3B8B2", "#93000A"),
        }
        bg, border, fg = styles.get(variant, styles["neutral"])
        self.update_pill.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; border: 1px solid {border}; color: {fg};"
            f"border-radius: 10px; padding: 2px 10px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ border-color: #2A14B4; }}"
        )

    def is_caption_drag_area(self, local_pos: QPoint) -> bool:
        """Returns True if local_pos is in the draggable title bar area (not on buttons/pill)."""
        child = self.childAt(local_pos)
        return child not in (self.update_pill, self.min_btn, self.max_btn, self.close_btn)

    def set_maximized(self, is_maximized: bool) -> None:
        self.max_btn.setText("❐" if is_maximized else "□")
        self.max_btn.setToolTip("Restore" if is_maximized else "Maximize")

    def set_update_status(self, snap: UpdateStatusSnapshot) -> None:
        state = snap.state
        if state == UpdateState.CHECKING:
            self.update_pill.setText("● Checking...")
            self._style_pill("neutral")
        elif state == UpdateState.UPDATE_AVAILABLE:
            self.update_pill.setText(f"● Update v{snap.latest_version}")
            self._style_pill("update")
        elif state == UpdateState.DOWNLOADING:
            pct = int(snap.progress.percent) if snap.progress else 0
            self.update_pill.setText(f"● Downloading {pct}%")
            self._style_pill("update")
        elif state == UpdateState.VERIFYING:
            self.update_pill.setText("● Verifying...")
            self._style_pill("update")
        elif state == UpdateState.READY_TO_INSTALL:
            self.update_pill.setText(f"● Install v{snap.latest_version}")
            self._style_pill("ok")
        elif state == UpdateState.INSTALLING:
            self.update_pill.setText("● Installing...")
            self._style_pill("update")
        elif state == UpdateState.FAILED:
            self.update_pill.setText("● Update failed")
            self._style_pill("error")
        else:
            self.update_pill.setText("● Up to date")
            self._style_pill("ok")

    def _toggle_maximize(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if sys.platform != "win32" and event.button() == Qt.MouseButton.LeftButton:
            if self.is_caption_drag_area(event.position().toPoint()):
                handle = self._window.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.is_caption_drag_area(event.position().toPoint()):
            self._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
