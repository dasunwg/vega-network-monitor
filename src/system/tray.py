from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def _resource_icon_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / "src" / "resources" / "vega.ico"


def create_vega_icon() -> QIcon:
    icon_path = _resource_icon_path()
    if icon_path.exists():
        return QIcon(str(icon_path))

    pixmap = QPixmap(32, 32)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#2A14B4"))
    painter.setPen(QColor("#2A14B4"))
    painter.drawRoundedRect(2, 2, 28, 28, 6, 6)
    painter.setPen(QColor("#FFFFFF"))
    painter.drawPolyline([
        (7, 22),
        (13, 11),
        (18, 17),
        (25, 9),
    ])
    painter.end()
    return QIcon(pixmap)


class TrayManager(QObject):
    """System tray manager (notification-free in V1)."""

    show_requested = Signal()
    exit_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.tray = QSystemTrayIcon(create_vega_icon(), self)
        self.tray.setToolTip("VEGA — Network Monitor")

        menu = QMenu()
        open_action = QAction("Open VEGA", menu)
        open_action.triggered.connect(self.show_requested.emit)
        exit_action = QAction("Exit", menu)
        exit_action.triggered.connect(self.exit_requested.emit)
        menu.addAction(open_action)
        menu.addSeparator()
        menu.addAction(exit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.show()

    def hide(self) -> None:
        self.tray.hide()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_requested.emit()
