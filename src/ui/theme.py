from __future__ import annotations

COLORS = {
    "primary": "#2A14B4",
    "primary_hover": "#4338CA",
    "primary_soft": "#EEF2FF",
    "secondary": "#006C4E",
    "secondary_soft": "#D1FAE5",
    "warning": "#9A5B00",
    "warning_soft": "#FEF3C7",
    "error": "#BA1A1A",
    "error_soft": "#FFDAD6",
    "surface": "#F5F7FA",
    "card": "#FFFFFF",
    "surface_low": "#EDF1F7",
    "surface_mid": "#E6EBF2",
    "text": "#1B1B23",
    "text_muted": "#464554",
    "border": "#D0D5E0",
}

APP_QSS = """
QWidget {
    font-family: "Segoe UI", "Instrument Sans", sans-serif;
    color: #1B1B23;
}
QMainWindow, QWidget#MainContainer {
    background-color: #F5F7FA;
}
QFrame#TitleBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #D0D5E0;
}
QFrame#Sidebar {
    background-color: #FFFFFF;
    border-right: 1px solid #D0D5E0;
}
QPushButton#NavButton {
    text-align: left;
    padding: 8px 12px;
    border-radius: 6px;
    border: none;
    background: transparent;
    color: #464554;
    font-size: 13px;
    font-weight: 600;
}
QPushButton#NavButton:hover {
    background-color: #EDF1F7;
    color: #1B1B23;
}
QPushButton#NavButton:checked {
    background-color: #EEF2FF;
    color: #1E1B4B;
}
QFrame#Card {
    background-color: #FFFFFF;
    border: 1px solid #D0D5E0;
    border-radius: 10px;
}
QFrame#SubCard {
    background-color: #EDF1F7;
    border: 1px solid #D0D5E0;
    border-radius: 8px;
}
QPushButton#PrimaryButton {
    background-color: #2A14B4;
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#PrimaryButton:hover {
    background-color: #4338CA;
}
QPushButton#SecondaryButton {
    background-color: #FFFFFF;
    color: #1B1B23;
    border: 1px solid #D0D5E0;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#SecondaryButton:hover {
    background-color: #EDF1F7;
}
QPushButton#DangerButton {
    background-color: #FFDAD6;
    color: #93000A;
    border: 1px solid #F3B8B2;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#DangerButton:hover {
    background-color: #BA1A1A;
    color: #FFFFFF;
}
QComboBox {
    background-color: #FFFFFF;
    border: 1px solid #D0D5E0;
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
    min-width: 140px;
}
QTableWidget {
    background-color: #FFFFFF;
    border: none;
    gridline-color: #E6EBF2;
    font-size: 12px;
    selection-background-color: #EEF2FF;
    selection-color: #1B1B23;
}
QHeaderView::section {
    background-color: #EDF1F7;
    color: #464554;
    border: none;
    border-bottom: 1px solid #D0D5E0;
    padding: 6px 10px;
    font-size: 11px;
    font-weight: 600;
    text-align: left;
}
QProgressBar {
    background-color: #EDF1F7;
    border: 1px solid #D0D5E0;
    border-radius: 4px;
    height: 8px;
    text-align: center;
}
QProgressBar::chunk {
    background-color: #2A14B4;
    border-radius: 3px;
}
"""
