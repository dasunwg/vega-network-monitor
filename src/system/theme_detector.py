from __future__ import annotations

import logging
import sys
from enum import Enum

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

logger = logging.getLogger("vega.theme")

PERSONALIZE_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


class ThemeMode(str, Enum):
    LIGHT = "light"
    DARK = "dark"


def _read_dword(key, value_name: str) -> int | None:
    try:
        import winreg

        val, _reg_type = winreg.QueryValueEx(key, value_name)
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    except (ImportError, OSError, TypeError, ValueError):
        return None
    return None


def read_windows_theme_preferences() -> tuple[ThemeMode | None, ThemeMode | None]:
    """Reads (app_theme, system_theme) from Windows Personalize registry settings."""
    if sys.platform != "win32":
        return None, None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE_REG_PATH) as key:
            app_val = _read_dword(key, "AppsUseLightTheme")
            sys_val = _read_dword(key, "SystemUsesLightTheme")
            app_theme = None if app_val is None else (ThemeMode.LIGHT if app_val != 0 else ThemeMode.DARK)
            sys_theme = None if sys_val is None else (ThemeMode.LIGHT if sys_val != 0 else ThemeMode.DARK)
            return app_theme, sys_theme
    except (ImportError, OSError):
        return None, None


def detect_windows_app_theme(default: ThemeMode = ThemeMode.LIGHT) -> ThemeMode:
    """Detects the Windows application theme, falling back to system theme, then default."""
    app_theme, sys_theme = read_windows_theme_preferences()
    if app_theme is not None:
        return app_theme
    if sys_theme is not None:
        return sys_theme
    return default


class WindowsThemeWatcher(QObject):
    """Monitors Windows application theme changes without requiring a restart."""

    theme_changed = Signal(object)

    def __init__(
        self,
        initial_theme: ThemeMode | None = None,
        poll_interval_ms: int = 2000,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._current_theme = initial_theme or detect_windows_app_theme()

        app = QApplication.instance()
        if app is not None:
            try:
                hints = app.styleHints()
                if hasattr(hints, "colorSchemeChanged"):
                    hints.colorSchemeChanged.connect(self._on_system_signal)
            except Exception:
                logger.debug("Qt colorSchemeChanged signal unavailable; using registry polling")

        self._timer = QTimer(self)
        self._timer.setInterval(max(500, poll_interval_ms))
        self._timer.timeout.connect(self.check_now)
        if sys.platform == "win32":
            self._timer.start()

    @property
    def current_theme(self) -> ThemeMode:
        return self._current_theme

    def _on_system_signal(self, *_args) -> None:
        self.check_now()

    def check_now(self) -> ThemeMode:
        detected = detect_windows_app_theme(default=self._current_theme)
        if detected != self._current_theme:
            self._current_theme = detected
            logger.info("Windows application theme changed to %s", detected.value)
            self.theme_changed.emit(detected)
        return self._current_theme

    def stop(self) -> None:
        self._timer.stop()
