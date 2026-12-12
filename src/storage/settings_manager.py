from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger("vega.settings")


DEFAULT_SETTINGS: dict[str, Any] = {
    "launch_on_startup": False,
    "start_minimized": False,
    "minimize_to_tray": True,
    "sidebar_visible": True,
    "default_page": "overview",
    "refresh_interval_ms": 1000,
    "speed_unit": "Mbps",
    "data_unit": "GB",
    "retention_days": 30,
    "auto_check_updates": True,
    "update_channel": "stable",
    "github_owner": "dasunwg",
    "github_repo": "vega-network-monitor",
    "last_update_check": None,
}


def get_app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        path = Path(base) / "VEGA"
    else:
        path = Path.home() / ".vega"
    path.mkdir(parents=True, exist_ok=True)
    return path


class SettingsManager:
    """Manages local JSON application preferences."""

    def __init__(self, settings_path: Path | None = None) -> None:
        self.path = settings_path or (get_app_data_dir() / "settings.json")
        self._settings: dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                with self.path.open("r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    merged = copy.deepcopy(DEFAULT_SETTINGS)
                    merged.update(loaded)
                    # Migrate legacy placeholder from pre-release configs while preserving custom overrides
                    if merged.get("github_owner") in (None, "", "USERNAME"):
                        merged["github_owner"] = DEFAULT_SETTINGS["github_owner"]
                    if str(merged.get("update_channel", "")).lower() not in ("stable", "developer"):
                        merged["update_channel"] = "stable"
                    else:
                        merged["update_channel"] = str(merged["update_channel"]).lower()
                    self._settings = merged
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning(
                    "Failed to load settings (%s); resetting to defaults",
                    type(exc).__name__,
                )
                self._settings = copy.deepcopy(DEFAULT_SETTINGS)
        else:
            self.save()
        return self.all()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as fh:
            json.dump(self._settings, fh, indent=2)
        tmp_path.replace(self.path)

    def get(self, key: str, default: Any = None) -> Any:
        return self._settings.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._settings[key] = value
        self.save()

    def all(self) -> dict[str, Any]:
        return copy.deepcopy(self._settings)

    def reset_defaults(self) -> dict[str, Any]:
        self._settings = copy.deepcopy(DEFAULT_SETTINGS)
        self.save()
        return self.all()
