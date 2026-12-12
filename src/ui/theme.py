from __future__ import annotations

from src.system.theme_detector import ThemeMode

LIGHT_COLORS: dict[str, str] = {
    "primary": "#2A14B4",
    "primary_hover": "#4338CA",
    "primary_soft": "#EEF2FF",
    "primary_soft_border": "#C7D2FE",
    "primary_text": "#1E1B4B",
    "secondary": "#006C4E",
    "secondary_soft": "#D1FAE5",
    "secondary_soft_border": "#A7F3D0",
    "secondary_text": "#003827",
    "warning": "#9A5B00",
    "warning_soft": "#FEF3C7",
    "error": "#BA1A1A",
    "error_soft": "#FFDAD6",
    "error_soft_border": "#F3B8B2",
    "error_text": "#93000A",
    "surface": "#F5F7FA",
    "card": "#FFFFFF",
    "surface_low": "#EDF1F7",
    "surface_mid": "#E6EBF2",
    "text": "#1B1B23",
    "text_muted": "#464554",
    "border": "#D0D5E0",
}

DARK_COLORS: dict[str, str] = {
    "primary": "#818CF8",
    "primary_hover": "#6366F1",
    "primary_soft": "#1E1B4B",
    "primary_soft_border": "#3730A3",
    "primary_text": "#E0E7FF",
    "secondary": "#34D399",
    "secondary_soft": "#064E3B",
    "secondary_soft_border": "#047857",
    "secondary_text": "#A7F3D0",
    "warning": "#FBBF24",
    "warning_soft": "#451A03",
    "error": "#F87171",
    "error_soft": "#450A0A",
    "error_soft_border": "#7F1D1D",
    "error_text": "#FECACA",
    "surface": "#0F1117",
    "card": "#171B24",
    "surface_low": "#1F2430",
    "surface_mid": "#272D3B",
    "text": "#F1F5F9",
    "text_muted": "#94A3B8",
    "border": "#2D3548",
}

# Backwards-compatible default palette alias
COLORS = LIGHT_COLORS


def get_palette(mode: ThemeMode | str = ThemeMode.LIGHT) -> dict[str, str]:
    normalized = mode.value if isinstance(mode, ThemeMode) else str(mode).lower()
    return DARK_COLORS if normalized == ThemeMode.DARK.value else LIGHT_COLORS


def build_app_qss(mode: ThemeMode | str = ThemeMode.LIGHT) -> str:
    c = get_palette(mode)
    return f"""
QWidget {{
    font-family: "Segoe UI", "Instrument Sans", sans-serif;
    color: {c["text"]};
}}
QMainWindow, QWidget#MainContainer {{
    background-color: {c["surface"]};
}}
QFrame#TitleBar {{
    background-color: {c["card"]};
    border-bottom: 1px solid {c["border"]};
}}
QFrame#Sidebar {{
    background-color: {c["card"]};
    border-right: 1px solid {c["border"]};
}}
QPushButton#NavButton {{
    text-align: left;
    padding: 8px 12px;
    border-radius: 6px;
    border: none;
    background: transparent;
    color: {c["text_muted"]};
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#NavButton:hover {{
    background-color: {c["surface_low"]};
    color: {c["text"]};
}}
QPushButton#NavButton:checked {{
    background-color: {c["primary_soft"]};
    color: {c["primary_text"]};
}}
QPushButton#NavToggleButton {{
    background-color: {c["card"]};
    border: 1px solid {c["border"]};
    border-radius: 6px;
    color: {c["text"]};
    font-size: 13px;
    font-weight: 700;
}}
QPushButton#NavToggleButton:hover {{
    border-color: {c["primary"]};
    background-color: {c["surface_low"]};
}}
QFrame#Card {{
    background-color: {c["card"]};
    border: 1px solid {c["border"]};
    border-radius: 10px;
}}
QFrame#SubCard {{
    background-color: {c["surface_low"]};
    border: 1px solid {c["border"]};
    border-radius: 8px;
}}
QPushButton#PrimaryButton {{
    background-color: {c["primary"]};
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#PrimaryButton:hover {{
    background-color: {c["primary_hover"]};
}}
QPushButton#PrimaryButton:disabled {{
    background-color: {c["surface_mid"]};
    color: {c["text_muted"]};
}}
QPushButton#SecondaryButton {{
    background-color: {c["card"]};
    color: {c["text"]};
    border: 1px solid {c["border"]};
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#SecondaryButton:hover {{
    background-color: {c["surface_low"]};
}}
QPushButton#DangerButton {{
    background-color: {c["error_soft"]};
    color: {c["error_text"]};
    border: 1px solid {c["error_soft_border"]};
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#DangerButton:hover {{
    background-color: {c["error"]};
    color: #FFFFFF;
}}
QCheckBox {{
    color: {c["text"]};
    spacing: 8px;
}}
QComboBox {{
    background-color: {c["card"]};
    color: {c["text"]};
    border: 1px solid {c["border"]};
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
    min-width: 140px;
}}
QComboBox QAbstractItemView {{
    background-color: {c["card"]};
    color: {c["text"]};
    border: 1px solid {c["border"]};
    selection-background-color: {c["primary_soft"]};
    selection-color: {c["primary_text"]};
}}
QTableWidget {{
    background-color: {c["card"]};
    color: {c["text"]};
    border: none;
    gridline-color: {c["surface_mid"]};
    font-size: 12px;
    selection-background-color: {c["primary_soft"]};
    selection-color: {c["primary_text"]};
}}
QHeaderView::section {{
    background-color: {c["surface_low"]};
    color: {c["text_muted"]};
    border: none;
    border-bottom: 1px solid {c["border"]};
    padding: 6px 10px;
    font-size: 11px;
    font-weight: 600;
    text-align: left;
}}
QProgressBar {{
    background-color: {c["surface_low"]};
    border: 1px solid {c["border"]};
    border-radius: 4px;
    height: 8px;
    text-align: center;
}}
QProgressBar::chunk {{
    background-color: {c["primary"]};
    border-radius: 3px;
}}
QMenu {{
    background-color: {c["card"]};
    color: {c["text"]};
    border: 1px solid {c["border"]};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 14px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {c["primary_soft"]};
    color: {c["primary_text"]};
}}
QMenu::item:disabled {{
    color: {c["text_muted"]};
    background-color: transparent;
}}
QMenu::separator {{
    height: 1px;
    background: {c["border"]};
    margin: 4px 8px;
}}
QToolTip {{
    background-color: {c["card"]};
    color: {c["text"]};
    border: 1px solid {c["border"]};
    padding: 4px 6px;
}}
"""


APP_QSS = build_app_qss(ThemeMode.LIGHT)
