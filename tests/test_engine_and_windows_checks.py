from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.services.verification_service import VerificationService


def test_authenticode_uses_create_no_window_on_win32(tmp_path: Path) -> None:
    fake_exe = tmp_path / "Vega-Setup-1.0.5.exe"
    fake_exe.write_bytes(b"mz")
    mock_res = MagicMock(stdout="True\n")

    with patch("src.services.verification_service.sys.platform", "win32"), patch(
        "src.services.verification_service.subprocess.run", return_value=mock_res
    ) as mock_run:
        ok = VerificationService.verify_windows_authenticode(fake_exe)
        assert ok is True
        kwargs = mock_run.call_args.kwargs
        expected_flag = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        assert kwargs["creationflags"] == expected_flag


def test_interruptible_event_wait_stops_immediately() -> None:
    from src.core.network_engine import NetworkEngineWorker

    worker = NetworkEngineWorker(interval_ms=5000)
    with patch("src.core.network_engine.psutil.net_io_counters", return_value={}):
        t = threading.Thread(target=worker.run, daemon=True)
        t.start()
        time.sleep(0.05)
        start = time.monotonic()
        worker.stop()
        t.join(timeout=1.0)
        elapsed = time.monotonic() - start
        assert not t.is_alive()
        assert elapsed < 0.5
