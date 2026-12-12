from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger("vega.startup")

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "VEGANetworkMonitor"


def set_windows_startup(enabled: bool, start_minimized: bool = False) -> bool:
    """Registers or removes VEGA from the current user's Windows startup Run key."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                exe_path = Path(sys.executable).resolve()
                if getattr(sys, "frozen", False):
                    cmd = f'"{exe_path}"'
                else:
                    main_script = Path(__file__).resolve().parents[1] / "main.py"
                    cmd = f'"{exe_path}" "{main_script}"'
                if start_minimized:
                    cmd += " --minimized"
                winreg.SetValueEx(key, APP_VALUE_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        logger.exception("Failed to update Windows startup registry entry (enabled=%s)", enabled)
        return False
