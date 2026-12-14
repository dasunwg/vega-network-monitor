from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.system.theme_detector import ThemeMode
from src.system.tray import create_vega_icon
from src.ui.theme import get_palette


class VegaSplashScreen(QWidget):
    """Lightweight, theme-aware startup splash displaying genuine initialization stages."""

    def __init__(self, version: str = "2.0.0", theme: ThemeMode = ThemeMode.LIGHT) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.SplashScreen
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self._theme = theme
        self.setFixedSize(420, 210)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.card = QFrame()
        self.card.setObjectName("SplashCard")
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(28, 24, 28, 22)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(create_vega_icon().pixmap(40, 40))
        top.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.title_lbl = QLabel("VEGA Network Monitor")
        self.title_lbl.setStyleSheet("font-size: 18px; font-weight: 700;")
        self.version_lbl = QLabel(f"v{version}")
        self.version_lbl.setStyleSheet("font-size: 12px; font-weight: 600;")
        title_col.addWidget(self.title_lbl)
        title_col.addWidget(self.version_lbl)
        top.addLayout(title_col)
        top.addStretch(1)
        lay.addLayout(top)

        lay.addStretch(1)

        self.stage_lbl = QLabel("Initializing...")
        self.stage_lbl.setStyleSheet("font-size: 12px; font-weight: 500;")
        lay.addWidget(self.stage_lbl)

        self.accent_bar = QFrame()
        self.accent_bar.setFixedHeight(3)
        lay.addWidget(self.accent_bar)

        root.addWidget(self.card)
        self.apply_theme(theme)

    def apply_theme(self, mode: ThemeMode) -> None:
        self._theme = mode
        p = get_palette(mode)
        self.card.setStyleSheet(
            f"QFrame#SplashCard {{ background-color: {p['card']}; border: 1px solid {p['border']}; border-radius: 12px; }}"
        )
        self.title_lbl.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {p['text']};")
        self.version_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {p['primary']};")
        self.stage_lbl.setStyleSheet(f"font-size: 12px; font-weight: 500; color: {p['text_muted']};")
        self.accent_bar.setStyleSheet(f"background-color: {p['primary']}; border-radius: 2px;")

    def set_stage(self, message: str) -> None:
        self.stage_lbl.setText(message)
