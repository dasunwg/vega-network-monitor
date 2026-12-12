from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock, patch

from src.system.theme_detector import ThemeMode, detect_windows_app_theme, read_windows_theme_preferences
from src.ui.theme import DARK_COLORS, LIGHT_COLORS, build_app_qss, get_palette


def _fake_winreg(values: dict[str, int]):
    mod = types.ModuleType("winreg")
    mod.HKEY_CURRENT_USER = object()

    class _KeyCtx:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    mod.OpenKey = MagicMock(return_value=_KeyCtx())

    def _query(_key, name: str):
        if name not in values:
            raise FileNotFoundError(name)
        return values[name], 4

    mod.QueryValueEx = _query
    return mod


def test_detect_prefers_app_theme_over_system_theme() -> None:
    fake = _fake_winreg({"AppsUseLightTheme": 1, "SystemUsesLightTheme": 0})
    with patch("src.system.theme_detector.sys.platform", "win32"), patch.dict(sys.modules, {"winreg": fake}):
        app_t, sys_t = read_windows_theme_preferences()
        assert app_t == ThemeMode.LIGHT
        assert sys_t == ThemeMode.DARK
        assert detect_windows_app_theme() == ThemeMode.LIGHT

    fake_dark = _fake_winreg({"AppsUseLightTheme": 0, "SystemUsesLightTheme": 1})
    with patch("src.system.theme_detector.sys.platform", "win32"), patch.dict(sys.modules, {"winreg": fake_dark}):
        assert detect_windows_app_theme() == ThemeMode.DARK


def test_detect_falls_back_to_system_theme_and_default() -> None:
    fake_sys_only = _fake_winreg({"SystemUsesLightTheme": 0})
    with patch("src.system.theme_detector.sys.platform", "win32"), patch.dict(sys.modules, {"winreg": fake_sys_only}):
        assert detect_windows_app_theme() == ThemeMode.DARK

    fake_err = types.ModuleType("winreg")
    fake_err.HKEY_CURRENT_USER = object()
    fake_err.OpenKey = MagicMock(side_effect=OSError("Registry unavailable"))
    with patch("src.system.theme_detector.sys.platform", "win32"), patch.dict(sys.modules, {"winreg": fake_err}):
        assert detect_windows_app_theme(default=ThemeMode.LIGHT) == ThemeMode.LIGHT

    with patch("src.system.theme_detector.sys.platform", "linux"):
        assert detect_windows_app_theme(default=ThemeMode.LIGHT) == ThemeMode.LIGHT


def test_theme_palettes_and_qss_generation() -> None:
    assert get_palette(ThemeMode.LIGHT) == LIGHT_COLORS
    assert get_palette(ThemeMode.DARK) == DARK_COLORS
    light_qss = build_app_qss(ThemeMode.LIGHT)
    dark_qss = build_app_qss(ThemeMode.DARK)
    assert LIGHT_COLORS["surface"] in light_qss
    assert DARK_COLORS["surface"] in dark_qss
    assert light_qss != dark_qss
