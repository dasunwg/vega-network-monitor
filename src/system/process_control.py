from __future__ import annotations

import os
from dataclasses import dataclass

import psutil

CRITICAL_WINDOWS_PROCESSES: frozenset[str] = frozenset(
    {
        "system",
        "system idle process",
        "registry",
        "memory compression",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "lsaiso.exe",
        "winlogon.exe",
        "svchost.exe",
        "dwm.exe",
        "fontdrvhost.exe",
        "sihost.exe",
        "taskhostw.exe",
        "audiodg.exe",
        "spoolsv.exe",
        "explorer.exe",
    }
)


@dataclass(slots=True)
class EndTaskResult:
    success: bool
    status: str  # "terminated", "protected", "identity_mismatch", "access_denied", "not_found", "error"
    message: str


def is_critical_process(pid: int, name: str) -> tuple[bool, str]:
    """Returns (is_protected, reason) for critical Windows or self processes."""
    if pid <= 4:
        return True, "System kernel or idle process (PID <= 4) cannot be terminated."
    if pid == os.getpid():
        return True, "VEGA cannot terminate itself from the Processes tab."
    clean = (name or "").strip().lower()
    if clean in CRITICAL_WINDOWS_PROCESSES:
        return True, f"'{name}' is a critical Windows process and is protected from termination."
    return False, ""


def terminate_process_safely(
    pid: int,
    expected_name: str,
    expected_create_time: float | None,
) -> EndTaskResult:
    """Safely terminates a process after critical-process and (pid, create_time) identity checks."""
    protected, reason = is_critical_process(pid, expected_name)
    if protected:
        return EndTaskResult(False, "protected", reason)

    try:
        proc = psutil.Process(pid)
        actual_name = proc.name()
        actual_create_time = proc.create_time()
    except psutil.NoSuchProcess:
        return EndTaskResult(False, "not_found", f"Process '{expected_name}' (PID {pid}) has already exited.")
    except psutil.AccessDenied:
        return EndTaskResult(
            False,
            "access_denied",
            f"Access denied while inspecting '{expected_name}' (PID {pid}). Administrator privileges may be required.",
        )
    except Exception as exc:
        return EndTaskResult(False, "error", f"Failed to inspect process PID {pid}: {exc}")

    # Validate identity to guard against PID reuse
    if expected_name and actual_name.lower() != expected_name.lower():
        return EndTaskResult(
            False,
            "identity_mismatch",
            f"Process identity changed for PID {pid} (expected '{expected_name}', found '{actual_name}'). Action cancelled.",
        )
    if expected_create_time is not None and abs(actual_create_time - expected_create_time) > 1.0:
        return EndTaskResult(
            False,
            "identity_mismatch",
            f"Process PID {pid} was reused by a newer instance. Action cancelled.",
        )

    try:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass
        return EndTaskResult(True, "terminated", f"Termination signal sent to '{actual_name}' (PID {pid}).")
    except psutil.NoSuchProcess:
        return EndTaskResult(False, "not_found", f"Process '{actual_name}' (PID {pid}) has already exited.")
    except psutil.AccessDenied:
        return EndTaskResult(
            False,
            "access_denied",
            f"Windows denied permission to end '{actual_name}' (PID {pid}).",
        )
    except Exception as exc:
        return EndTaskResult(False, "error", f"Could not end '{actual_name}' (PID {pid}): {exc}")
