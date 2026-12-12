from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger("vega.installer")


def launch_verified_installer(installer_path: Path) -> bool:
    """Launches a verified Vega-Setup-{version}.exe so Inno Setup replaces VEGA and relaunches it."""
    if not installer_path.exists():
        return False
    if sys.platform != "win32":
        return False
    try:
        subprocess.Popen(
            [str(installer_path), "/SP-", "/SILENT", "/CLOSEAPPLICATIONS"],
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
        return True
    except OSError:
        logger.exception("Failed to launch verified installer: %s", installer_path.name)
        return False
