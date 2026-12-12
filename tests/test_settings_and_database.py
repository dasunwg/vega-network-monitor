from __future__ import annotations

import json
from pathlib import Path

from src.storage.database import DatabaseManager
from src.storage.settings_manager import DEFAULT_SETTINGS, SettingsManager


def test_settings_persistence_and_reset(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    mgr = SettingsManager(path)
    assert mgr.get("speed_unit") == DEFAULT_SETTINGS["speed_unit"]
    assert mgr.get("sidebar_visible") is True
    assert mgr.get("github_owner") == "dasunwg"

    mgr.set("speed_unit", "MB/s")
    mgr.set("sidebar_visible", False)
    reloaded = SettingsManager(path)
    assert reloaded.get("speed_unit") == "MB/s"
    assert reloaded.get("sidebar_visible") is False

    reloaded.reset_defaults()
    assert reloaded.get("speed_unit") == DEFAULT_SETTINGS["speed_unit"]
    assert reloaded.get("sidebar_visible") is True


def test_settings_migrates_legacy_github_owner_placeholder(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"github_owner": "USERNAME", "speed_unit": "MB/s"}), encoding="utf-8")
    mgr = SettingsManager(path)
    assert mgr.get("github_owner") == "dasunwg"
    assert mgr.get("speed_unit") == "MB/s"


def test_database_persists_totals_and_update_history(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "vega.db")
    assert db.get_persisted_totals() == (0, 0)

    db.save_persisted_totals(1024, 512)
    assert db.get_persisted_totals() == (1024, 512)

    db.log_update_event("1.0.5", "1.1.0", "update_available", "Found v1.1.0")
    events = db.recent_update_events(5)
    assert len(events) == 1
    assert events[0]["detected_version"] == "1.1.0"
