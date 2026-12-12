from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from src.system.theme_detector import ThemeMode, detect_windows_app_theme
from src.ui.theme import get_palette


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
    """System tray manager with theme-aware context menu and update check action."""

    show_requested = Signal()
    check_updates_requested = Signal()
    exit_requested = Signal()

    def __init__(self, parent: QObject | None = None, initial_theme: ThemeMode | None = None) -> None:
        super().__init__(parent)
        self.tray = QSystemTrayIcon(create_vega_icon(), self)
        self.tray.setToolTip("VEGA — Network Monitor")

        self.menu = QMenu()
        self.header_action = QAction("VEGA Network Monitor", self.menu)
        self.header_action.setEnabled(False)

        self.open_action = QAction("Open VEGA", self.menu)
        self.open_action.triggered.connect(self.show_requested.emit)

        self.check_updates_action = QAction("Check for Updates", self.menu)
        self.check_updates_action.triggered.connect(self.check_updates_requested.emit)

        self.exit_action = QAction("Exit", self.menu)
        self.exit_action.triggered.connect(self.exit_requested.emit)

        self.menu.addAction(self.header_action)
        self.menu.addSeparator()
        self.menu.addAction(self.open_action)
        self.menu.addAction(self.check_updates_action)
        self.menu.addSeparator()
        self.menu.addAction(self.exit_action)

        self.apply_theme(initial_theme or detect_windows_app_theme())

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.show()

    def apply_theme(self, mode: ThemeMode) -> None:
        p = get_palette(mode)
        self.menu.setStyleSheet(
            f"""
            QMenu {{
                background-color: {p["card"]};
                color: {p["text"]};
                border: 1px solid {p["border"]};
                padding: 4px;
            }}
            QMenu::item {{
                background-color: transparent;
                color: {p["text"]};
                padding: 6px 16px;
                border-radius: 4px;
            }}
            QMenu::item:selected {{
                background-color: {p["primary_soft"]};
                color: {p["primary_text"]};
            }}
            QMenu::item:disabled {{
                color: {p["text_muted"]};
                background-color: transparent;
                font-weight: 600;
            }}
            QMenu::separator {{
                height: 1px;
                background: {p["border"]};
                margin: 4px 8px;
            }}
            """
        )

    def set_update_checking(self, checking: bool) -> None:
        self.check_updates_action.setEnabled(not checking)
        self.check_updates_action.setText("Checking for Updates..." if checking else "Check for Updates")

    def show_notification(
        self,
        title: str,
        message: str,
        icon: QSystemTrayIcon.MessageIcon = QSystemTrayIcon.MessageIcon.Information,
        timeout_ms: int = 5000,
    ) -> None:
        try:
            if QSystemTrayIcon.supportsMessages():
                self.tray.showMessage(title, message, icon, timeout_ms)
        except Exception:
            pass

    def hide(self) -> None:
        self.tray.hide()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_requested.emit()
