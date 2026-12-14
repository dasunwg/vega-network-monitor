from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

import psutil
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

logger = logging.getLogger("vega.processes")

CATEGORY_FOREGROUND = "Foreground"
CATEGORY_BACKGROUND = "Background"
CATEGORY_WINDOWS = "Windows"
CATEGORY_OTHER = "Other"

_WINDOWS_PROCESS_NAMES: frozenset[str] = frozenset(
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
        "conhost.exe",
        "dllhost.exe",
        "runtimebroker.exe",
        "searchhost.exe",
        "startmenuexperiencehost.exe",
        "ctfmon.exe",
        "explorer.exe",
        "wudfhost.exe",
        "dashost.exe",
        "securityhealthservice.exe",
        "msmpeng.exe",
    }
)


@dataclass(slots=True)
class ProcessEntry:
    pid: int
    name: str
    category: str
    rx_bps: float | None
    tx_bps: float | None
    status: str
    connection_count: int
    create_time: float | None
    username: str


@dataclass(slots=True)
class ProcessSnapshot:
    entries: list[ProcessEntry]
    measurement_available: bool
    measurement_note: str
    captured_at: float


def _get_foreground_pids() -> set[int]:
    """Returns PIDs owning at least one visible top-level window on Windows."""
    if sys.platform != "win32":
        return set()
    pids: set[int] = set()
    try:
        user32 = ctypes.windll.user32
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    pid = wintypes.DWORD(0)
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if pid.value:
                        pids.add(int(pid.value))
            return True

        cb_ref = enum_proc(_cb)
        user32.EnumWindows(cb_ref, 0)
    except Exception:
        logger.debug("EnumWindows failed for foreground PID detection", exc_info=True)
    return pids


# --- Windows IP Helper (iphlpapi.dll) TCP EStats attribution ---
_AF_INET = 2
_TCP_TABLE_OWNER_PID_ALL = 5
_TCP_ESTATS_DATA = 1
_ERROR_INSUFFICIENT_BUFFER = 122


class _MIB_TCPROW_OWNER_PID(ctypes.Structure):
    _fields_ = [
        ("dwState", wintypes.DWORD),
        ("dwLocalAddr", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwRemoteAddr", wintypes.DWORD),
        ("dwRemotePort", wintypes.DWORD),
        ("dwOwningPid", wintypes.DWORD),
    ]


class _MIB_TCPROW_LH(ctypes.Structure):
    _fields_ = [
        ("dwState", wintypes.DWORD),
        ("dwLocalAddr", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwRemoteAddr", wintypes.DWORD),
        ("dwRemotePort", wintypes.DWORD),
    ]


class _TCP_ESTATS_DATA_RW_v0(ctypes.Structure):
    _fields_ = [("EnableCollection", ctypes.c_ubyte)]


class _TCP_ESTATS_DATA_ROD_v0(ctypes.Structure):
    _fields_ = [
        ("DataBytesOut", ctypes.c_uint64),
        ("DataSegsOut", ctypes.c_uint64),
        ("DataBytesIn", ctypes.c_uint64),
        ("DataSegsIn", ctypes.c_uint64),
        ("SegsOut", ctypes.c_uint64),
        ("SegsIn", ctypes.c_uint64),
        ("SoftErrors", ctypes.c_uint32),
        ("SoftErrorReason", ctypes.c_uint32),
        ("SndUna", ctypes.c_uint32),
        ("SndNxt", ctypes.c_uint32),
        ("SndMax", ctypes.c_uint32),
        ("ThruBytesAcked", ctypes.c_uint64),
        ("RcvNxt", ctypes.c_uint32),
        ("ThruBytesReceived", ctypes.c_uint64),
    ]


class WindowsTcpAttributionSampler:
    """Measures per-PID TCP byte rates via Windows iphlpapi EStats when permitted."""

    def __init__(self) -> None:
        self._prev_conn_bytes: dict[tuple[int, int, int, int, int], tuple[int, int]] = {}
        self._prev_time: float | None = None

    def sample(self) -> tuple[dict[int, tuple[float, float]] | None, dict[int, int], str]:
        """Returns (pid_speeds_or_None, pid_conn_counts, note)."""
        if sys.platform != "win32":
            return None, {}, "Per-process Windows TCP attribution is only available on Windows."

        try:
            iphlpapi = ctypes.windll.iphlpapi
            size = wintypes.DWORD(0)
            ret = iphlpapi.GetExtendedTcpTable(
                None, ctypes.byref(size), False, _AF_INET, _TCP_TABLE_OWNER_PID_ALL, 0
            )
            if ret not in (0, _ERROR_INSUFFICIENT_BUFFER) or size.value == 0:
                return None, {}, "Unable to query Windows TCP connection table."

            buf = ctypes.create_string_buffer(size.value)
            ret = iphlpapi.GetExtendedTcpTable(
                buf, ctypes.byref(size), False, _AF_INET, _TCP_TABLE_OWNER_PID_ALL, 0
            )
            if ret != 0:
                return None, {}, f"GetExtendedTcpTable returned error {ret}."

            num_entries = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD)).contents.value
            row_size = ctypes.sizeof(_MIB_TCPROW_OWNER_PID)
            base_addr = ctypes.addressof(buf) + ctypes.sizeof(wintypes.DWORD)

            now = time.monotonic()
            elapsed = (now - self._prev_time) if self._prev_time is not None else 0.0
            conn_counts: dict[int, int] = {}
            curr_conn_bytes: dict[tuple[int, int, int, int, int], tuple[int, int]] = {}
            pid_deltas: dict[int, list[int]] = {}
            estats_denied = False
            estats_succeeded = 0

            rw = _TCP_ESTATS_DATA_RW_v0(EnableCollection=1)
            rod = _TCP_ESTATS_DATA_ROD_v0()

            for i in range(num_entries):
                row = _MIB_TCPROW_OWNER_PID.from_address(base_addr + i * row_size)
                pid = int(row.dwOwningPid)
                conn_counts[pid] = conn_counts.get(pid, 0) + 1

                # Skip LISTEN (state == 2)
                if row.dwState == 2:
                    continue

                tcp_row = _MIB_TCPROW_LH(
                    dwState=row.dwState,
                    dwLocalAddr=row.dwLocalAddr,
                    dwLocalPort=row.dwLocalPort,
                    dwRemoteAddr=row.dwRemoteAddr,
                    dwRemotePort=row.dwRemotePort,
                )
                set_rc = iphlpapi.SetPerTcpConnectionEStats(
                    ctypes.byref(tcp_row),
                    _TCP_ESTATS_DATA,
                    ctypes.byref(rw),
                    0,
                    ctypes.sizeof(rw),
                    0,
                )
                if set_rc == 5:  # ERROR_ACCESS_DENIED
                    estats_denied = True
                    continue
                if set_rc != 0:
                    continue

                get_rc = iphlpapi.GetPerTcpConnectionEStats(
                    ctypes.byref(tcp_row),
                    _TCP_ESTATS_DATA,
                    None,
                    0,
                    0,
                    None,
                    0,
                    0,
                    ctypes.byref(rod),
                    0,
                    ctypes.sizeof(rod),
                )
                if get_rc == 0:
                    estats_succeeded += 1
                    key = (
                        pid,
                        int(row.dwLocalAddr),
                        int(row.dwLocalPort),
                        int(row.dwRemoteAddr),
                        int(row.dwRemotePort),
                    )
                    bytes_in = int(rod.DataBytesIn)
                    bytes_out = int(rod.DataBytesOut)
                    curr_conn_bytes[key] = (bytes_in, bytes_out)
                    if elapsed > 0.05 and key in self._prev_conn_bytes:
                        prev_in, prev_out = self._prev_conn_bytes[key]
                        d_in = max(0, bytes_in - prev_in)
                        d_out = max(0, bytes_out - prev_out)
                        acc = pid_deltas.setdefault(pid, [0, 0])
                        acc[0] += d_in
                        acc[1] += d_out

            self._prev_conn_bytes = curr_conn_bytes
            self._prev_time = now

            if estats_succeeded == 0 and estats_denied:
                return (
                    None,
                    conn_counts,
                    "Per-process byte rates are Unavailable (Windows requires Administrator privileges for TCP EStats). Showing live connection counts.",
                )

            if elapsed <= 0.05:
                return (
                    {},
                    conn_counts,
                    "Collecting initial per-process TCP EStats baseline...",
                )

            speeds = {
                pid: (vals[0] / elapsed, vals[1] / elapsed)
                for pid, vals in pid_deltas.items()
            }
            return speeds, conn_counts, "Per-process TCP byte rates active (UDP traffic excluded by Windows EStats)."
        except Exception as exc:
            logger.debug("Windows TCP attribution failed: %s", exc, exc_info=True)
            return None, {}, "Per-process network measurement unavailable on this system."


def classify_process(
    pid: int,
    name: str,
    exe: str | None,
    username: str | None,
    foreground_pids: set[int],
    current_user: str,
) -> str:
    lower_name = (name or "").strip().lower()
    lower_exe = (exe or "").strip().lower()
    lower_user = (username or "").strip().lower()

    if (
        pid <= 4
        or lower_name in _WINDOWS_PROCESS_NAMES
        or "\\windows\\system32\\" in lower_exe
        or "\\windows\\syswow64\\" in lower_exe
        or lower_user.endswith(("\\system", "\\local service", "\\network service"))
        or lower_user in ("nt authority\\system", "nt authority\\local service", "nt authority\\network service")
    ):
        return CATEGORY_WINDOWS

    if pid in foreground_pids:
        return CATEGORY_FOREGROUND

    if current_user and lower_user.endswith(current_user.lower()):
        return CATEGORY_BACKGROUND

    if lower_exe:
        return CATEGORY_BACKGROUND

    return CATEGORY_OTHER


class ProcessMonitorService(QObject):
    """Non-blocking process enumerator and per-process network attribution service."""

    snapshot_ready = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool.globalInstance()
        self._sampler = WindowsTcpAttributionSampler()
        self._in_flight = False
        self._current_user = os.environ.get("USERNAME", "")

    def refresh(self) -> None:
        if self._in_flight:
            return
        self._in_flight = True
        self._pool.start(_ProcessScanRunnable(self))

    def collect_snapshot(self) -> ProcessSnapshot:
        foreground_pids = _get_foreground_pids()
        pid_speeds, conn_counts, note = self._sampler.sample()
        measurement_available = pid_speeds is not None

        entries: list[ProcessEntry] = []
        for proc in psutil.process_iter(["pid", "name", "exe", "username", "create_time"]):
            try:
                info = proc.info
                pid = int(info.get("pid") or 0)
                name = str(info.get("name") or f"PID {pid}")
                exe = info.get("exe")
                username = str(info.get("username") or "")
                create_time = info.get("create_time")
                category = classify_process(pid, name, exe, username, foreground_pids, self._current_user)

                conns = conn_counts.get(pid, 0)
                if pid_speeds is not None:
                    rx_bps, tx_bps = pid_speeds.get(pid, (0.0, 0.0))
                    if rx_bps > 0 or tx_bps > 0:
                        status = f"Active ({conns} TCP)" if conns else "Active"
                    elif conns > 0:
                        status = f"Connected ({conns} TCP)"
                    else:
                        status = "Idle"
                else:
                    rx_bps = None
                    tx_bps = None
                    status = f"Connected ({conns} TCP)" if conns > 0 else "Idle"

                entries.append(
                    ProcessEntry(
                        pid=pid,
                        name=name,
                        category=category,
                        rx_bps=rx_bps,
                        tx_bps=tx_bps,
                        status=status,
                        connection_count=conns,
                        create_time=float(create_time) if create_time is not None else None,
                        username=username,
                    )
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            except Exception:
                continue

        entries.sort(
            key=lambda e: (
                (e.rx_bps or 0.0) + (e.tx_bps or 0.0),
                e.connection_count,
                e.category == CATEGORY_FOREGROUND,
                e.name.lower(),
            ),
            reverse=True,
        )
        return ProcessSnapshot(
            entries=entries,
            measurement_available=measurement_available,
            measurement_note=note,
            captured_at=time.time(),
        )


class _ProcessScanRunnable(QRunnable):
    def __init__(self, service: ProcessMonitorService) -> None:
        super().__init__()
        self._service = service

    def run(self) -> None:
        try:
            snap = self._service.collect_snapshot()
            self._service.snapshot_ready.emit(snap)
        except Exception:
            logger.exception("Unhandled error scanning processes")
        finally:
            self._service._in_flight = False
