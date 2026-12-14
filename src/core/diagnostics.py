from __future__ import annotations

import logging
import re
import socket
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

logger = logging.getLogger("vega.diagnostics")

_PING_TIME_RE = re.compile(r"time[=<]\s*(\d+(?:\.\d+)?)\s*ms", re.IGNORECASE)


@dataclass(slots=True)
class LatencySample:
    ts: float
    target: str
    rtt_ms: float | None
    reachable: bool


@dataclass(slots=True)
class OutageStatus:
    local_link_up: bool
    internet_reachable: bool
    outage_active: bool
    consecutive_failures: int
    last_rtt_ms: float | None
    summary: str


@dataclass(slots=True)
class DiagnosticCheck:
    name: str
    status: str  # "Pass", "Fail", "Warn", "Skipped"
    detail: str


def ping_host(host: str, timeout_ms: int = 1500) -> float | None:
    """Pings a host once and returns RTT in milliseconds, or None if unreachable."""
    clean_host = (host or "").strip()
    if not clean_host or clean_host in ("Unavailable", "—"):
        return None

    if sys.platform == "win32":
        cmd = ["ping", "-n", "1", "-w", str(max(200, int(timeout_ms))), clean_host]
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    else:
        timeout_sec = max(1, int((timeout_ms + 999) // 1000))
        cmd = ["ping", "-c", "1", "-W", str(timeout_sec), clean_host]
        creation_flags = 0

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(2.0, (timeout_ms / 1000.0) + 1.0),
            creationflags=creation_flags,
        )
        if proc.returncode == 0:
            match = _PING_TIME_RE.search(proc.stdout)
            if match:
                return float(match.group(1))
            if "<1ms" in proc.stdout.lower():
                return 0.5
            return 1.0
    except Exception:
        logger.debug("Ping command failed for %s", clean_host, exc_info=True)
    return None


def tcp_probe(host: str, port: int = 443, timeout_sec: float = 2.0) -> float | None:
    """Measures TCP handshake latency in ms as a fallback when ICMP is blocked."""
    start = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout_sec):
            return (time.monotonic() - start) * 1000.0
    except OSError:
        return None


def check_internet_reachability(targets: tuple[str, ...] = ("1.1.1.1", "8.8.8.8")) -> tuple[bool, float | None, str]:
    """Checks external reachability across multiple targets (ICMP ping then TCP/443)."""
    for target in targets:
        rtt = ping_host(target, timeout_ms=1200)
        if rtt is not None:
            return True, rtt, target
    for target in targets:
        rtt = tcp_probe(target, port=443, timeout_sec=1.5)
        if rtt is not None:
            return True, rtt, target
    return False, None, targets[0]


def run_network_diagnostics(
    local_connected: bool,
    adapter_name: str,
    gateway: str | None,
) -> list[DiagnosticCheck]:
    """Runs non-destructive read-only diagnostics and returns factual check results."""
    checks: list[DiagnosticCheck] = []

    if local_connected:
        checks.append(
            DiagnosticCheck(
                "Local Network Adapter",
                "Pass",
                f"Active adapter '{adapter_name}' is up with a usable IP address.",
            )
        )
    else:
        checks.append(
            DiagnosticCheck(
                "Local Network Adapter",
                "Fail",
                "No active adapter with a usable IP address was detected. Check cable, Wi-Fi, or adapter settings.",
            )
        )

    if gateway and gateway not in ("Unavailable", "—"):
        gw_rtt = ping_host(gateway, timeout_ms=1200)
        if gw_rtt is not None:
            checks.append(
                DiagnosticCheck(
                    "Default Gateway",
                    "Pass",
                    f"Gateway {gateway} responded in {gw_rtt:.1f} ms.",
                )
            )
        else:
            checks.append(
                DiagnosticCheck(
                    "Default Gateway",
                    "Warn",
                    f"Gateway {gateway} did not respond to ICMP ping (may be filtered or unreachable).",
                )
            )
    else:
        checks.append(
            DiagnosticCheck(
                "Default Gateway",
                "Skipped",
                "No IPv4 default gateway reported for the active adapter.",
            )
        )

    try:
        t0 = time.monotonic()
        addrs = socket.getaddrinfo("example.com", 443, type=socket.SOCK_STREAM)
        dns_ms = (time.monotonic() - t0) * 1000.0
        resolved = addrs[0][4][0] if addrs else "resolved"
        checks.append(
            DiagnosticCheck(
                "DNS Resolution",
                "Pass",
                f"Resolved example.com ({resolved}) in {dns_ms:.1f} ms.",
            )
        )
    except OSError as exc:
        checks.append(
            DiagnosticCheck(
                "DNS Resolution",
                "Fail",
                f"DNS lookup failed ({exc}). Check DNS server settings or internet connectivity.",
            )
        )

    ok, rtt, target = check_internet_reachability()
    if ok and rtt is not None:
        checks.append(
            DiagnosticCheck(
                "External Internet",
                "Pass",
                f"Reached {target} in {rtt:.1f} ms.",
            )
        )
    else:
        checks.append(
            DiagnosticCheck(
                "External Internet",
                "Fail",
                "Could not reach external targets (1.1.1.1, 8.8.8.8) via ICMP or TCP/443.",
            )
        )

    return checks


class _DiagSignals(QObject):
    latency_ready = Signal(object, object)  # (LatencySample, OutageStatus)
    diagnostics_ready = Signal(list)
    outage_changed = Signal(bool, str)  # (outage_active, detail)


class _LatencyProbeRunnable(QRunnable):
    def __init__(self, service: NetworkDiagnosticsService, local_link_up: bool) -> None:
        super().__init__()
        self._service = service
        self._local_link_up = local_link_up

    def run(self) -> None:
        try:
            if not self._local_link_up:
                sample = LatencySample(time.time(), "local", None, False)
                self._service._handle_probe_result(sample, local_link_up=False)
                return
            ok, rtt, target = check_internet_reachability()
            sample = LatencySample(time.time(), target, rtt, ok)
            self._service._handle_probe_result(sample, local_link_up=True)
        except Exception:
            logger.exception("Unhandled error in latency probe")
        finally:
            self._service._probe_in_flight = False


class _DiagnosticsRunnable(QRunnable):
    def __init__(
        self,
        signals: _DiagSignals,
        local_connected: bool,
        adapter_name: str,
        gateway: str | None,
    ) -> None:
        super().__init__()
        self._signals = signals
        self._local_connected = local_connected
        self._adapter_name = adapter_name
        self._gateway = gateway

    def run(self) -> None:
        try:
            results = run_network_diagnostics(self._local_connected, self._adapter_name, self._gateway)
            self._signals.diagnostics_ready.emit(results)
        except Exception:
            logger.exception("Unhandled error running network diagnostics")
            self._signals.diagnostics_ready.emit([])


class NetworkDiagnosticsService(QObject):
    """Non-blocking latency monitor, 2-strike outage detector, and diagnostics runner."""

    latency_updated = Signal(object, object)  # (LatencySample, OutageStatus)
    diagnostics_completed = Signal(list)
    outage_state_changed = Signal(bool, str)

    _OUTAGE_FAILURE_THRESHOLD = 2

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool.globalInstance()
        self._signals = _DiagSignals(self)
        self._signals.latency_ready.connect(self.latency_updated)
        self._signals.diagnostics_ready.connect(self.diagnostics_completed)
        self._signals.outage_changed.connect(self.outage_state_changed)

        self._probe_in_flight = False
        self._consecutive_failures = 0
        self._outage_active = False
        self.latency_history: deque[LatencySample] = deque(maxlen=60)
        self._last_status = OutageStatus(True, True, False, 0, None, "Checking...")

    def last_status(self) -> OutageStatus:
        return self._last_status

    def probe_latency(self, local_link_up: bool) -> None:
        if self._probe_in_flight:
            return
        self._probe_in_flight = True
        self._pool.start(_LatencyProbeRunnable(self, local_link_up))

    def run_diagnostics(self, local_connected: bool, adapter_name: str, gateway: str | None) -> None:
        self._pool.start(_DiagnosticsRunnable(self._signals, local_connected, adapter_name, gateway))

    def _handle_probe_result(self, sample: LatencySample, local_link_up: bool) -> None:
        self.latency_history.append(sample)
        prev_outage = self._outage_active

        if not local_link_up:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self._OUTAGE_FAILURE_THRESHOLD:
                self._outage_active = True
            summary = "No local network link"
        elif sample.reachable:
            self._consecutive_failures = 0
            self._outage_active = False
            summary = f"{sample.rtt_ms:.0f} ms ({sample.target})" if sample.rtt_ms is not None else "Online"
        else:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self._OUTAGE_FAILURE_THRESHOLD:
                self._outage_active = True
                summary = "Internet Outage Detected"
            else:
                summary = "Transient probe timeout (verifying...)"

        status = OutageStatus(
            local_link_up=local_link_up,
            internet_reachable=sample.reachable,
            outage_active=self._outage_active,
            consecutive_failures=self._consecutive_failures,
            last_rtt_ms=sample.rtt_ms,
            summary=summary,
        )
        self._last_status = status
        self._signals.latency_ready.emit(sample, status)

        if self._outage_active != prev_outage:
            detail = (
                "External targets unreachable across consecutive checks"
                if self._outage_active
                else f"Internet connectivity restored ({summary})"
            )
            self._signals.outage_changed.emit(self._outage_active, detail)
