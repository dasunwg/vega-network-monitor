from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from src.core.update_manager import UpdateManager, UpdateState
from src.services.github_service import GitHubRelease, GitHubServiceError
from src.storage.database import DatabaseManager
from src.storage.settings_manager import SettingsManager
from src.system.theme_detector import ThemeMode
from src.system.tray import TrayManager
from src.ui.theme import DARK_COLORS, LIGHT_COLORS


def test_tray_menu_structure_and_theme_styles() -> None:
    tray_mgr = TrayManager(initial_theme=ThemeMode.LIGHT)
    actions = tray_mgr.menu.actions()
    texts = [a.text() for a in actions if not a.isSeparator()]
    assert texts == ["VEGA Network Monitor", "Open VEGA", "Check for Updates", "Exit"]
    assert tray_mgr.header_action.isEnabled() is False
    assert tray_mgr.open_action.isEnabled() is True
    assert tray_mgr.check_updates_action.isEnabled() is True
    assert tray_mgr.exit_action.isEnabled() is True

    light_qss = tray_mgr.menu.styleSheet()
    assert LIGHT_COLORS["card"] in light_qss
    assert LIGHT_COLORS["text"] in light_qss
    assert LIGHT_COLORS["primary_soft"] in light_qss

    tray_mgr.apply_theme(ThemeMode.DARK)
    dark_qss = tray_mgr.menu.styleSheet()
    assert DARK_COLORS["card"] in dark_qss
    assert DARK_COLORS["text"] in dark_qss
    assert DARK_COLORS["primary_soft"] in dark_qss
    assert light_qss != dark_qss

    tray_mgr.set_update_checking(True)
    assert tray_mgr.check_updates_action.isEnabled() is False
    assert "Checking" in tray_mgr.check_updates_action.text()
    tray_mgr.set_update_checking(False)
    assert tray_mgr.check_updates_action.isEnabled() is True
    assert tray_mgr.check_updates_action.text() == "Check for Updates"


def test_tray_notification_handles_support_and_errors() -> None:
    tray_mgr = TrayManager(initial_theme=ThemeMode.LIGHT)
    with patch("src.system.tray.QSystemTrayIcon.supportsMessages", return_value=True), patch.object(
        tray_mgr.tray, "showMessage"
    ) as mock_show:
        tray_mgr.show_notification("Title", "Body")
        mock_show.assert_called_once()

    with patch("src.system.tray.QSystemTrayIcon.supportsMessages", return_value=False), patch.object(
        tray_mgr.tray, "showMessage"
    ) as mock_show:
        tray_mgr.show_notification("Title", "Body")
        mock_show.assert_not_called()


def test_update_manager_prevents_duplicate_checks_and_handles_errors(tmp_path: Path) -> None:
    settings = SettingsManager(tmp_path / "settings.json")
    db = DatabaseManager(tmp_path / "vega.db")
    mgr = UpdateManager("1.1.0", settings, db)

    # Duplicate simultaneous check is ignored while CHECKING
    mgr._state = UpdateState.CHECKING
    with patch.object(mgr._pool, "start") as mock_start:
        mgr.check_for_updates()
        mock_start.assert_not_called()

    # Successful check -> UPDATE_AVAILABLE
    mgr._state = UpdateState.UP_TO_DATE
    snapshots = []
    mgr.status_changed.connect(snapshots.append)
    fake_release = GitHubRelease(
        tag_name="v1.1.1",
        version="1.1.1",
        name="VEGA 1.1.1",
        published_at="2026-12-12T00:00:00Z",
        body="Theme & tray UX",
        prerelease=False,
        draft=False,
        assets=[],
    )
    with patch.object(mgr.github, "fetch_latest_release", return_value=fake_release):
        mgr._run_check()
    assert mgr.current_snapshot().state == UpdateState.UPDATE_AVAILABLE
    assert snapshots[-1].latest_version == "1.1.1"

    # GitHubServiceError -> FAILED with useful message
    with patch.object(mgr.github, "fetch_latest_release", side_effect=GitHubServiceError("No published stable release found.")):
        mgr._run_check()
    assert mgr.current_snapshot().state == UpdateState.FAILED
    assert "no published stable release" in snapshots[-1].message.lower()

    # Unexpected exception -> FAILED without crashing worker
    with patch.object(mgr.github, "fetch_latest_release", side_effect=RuntimeError("boom")):
        mgr._run_check()
    assert mgr.current_snapshot().state == UpdateState.FAILED
    assert "boom" in snapshots[-1].message.lower()
