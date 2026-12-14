from __future__ import annotations

import logging
import socket
import threading
import time
from dataclasses import dataclass, field

import psutil
from PySide6.QtCore import QObject, QThread, Signal

logger = logging.getLogger("vega.network_engine")

VIRTUAL_KEYWORDS = (
    "vethernet",
    "virtual",
    "wsl",
    "vmware",
    "virtualbox",
    "vbox",
    "hyper-v",
    "tailscale",
    "wireguard",
    "vpn",
    "tun",
    "tap",
)

_TYPE_PRIORITY = {
    "Ethernet": 3,
    "Wi-Fi": 3,
    "Network": 2,
    "Bluetooth": 1,
    "Virtual": 0,
}

_LAST_ADAPTER_DIAG_SIG: tuple | None = None
_LAST_ADAPTER_DIAG_MONO: float = 0.0


@dataclass(slots=True)
class TelemetrySnapshot:
    connected: bool
    adapter_name: str
    connection_type: str
    link_speed_mbps: int
    rx_bps: float
    tx_bps: float
    session_rx_bytes: int
    session_tx_bytes: int
    total_rx_bytes: int
    total_tx_bytes: int
    uptime_seconds: int
    adapter_speeds: dict[str, tuple[float, float]] = field(default_factory=dict)


def infer_connection_type(name: str) -> str:
    lower = name.lower()
    if any(k in lower for k in VIRTUAL_KEYWORDS):
        return "Virtual"
    if any(k in lower for k in ("wi-fi", "wifi", "wlan", "wireless")):
        return "Wi-Fi"
    if any(k in lower for k in ("eth", "ethernet", "lan", "realtek", "intel(r) i2")):
        return "Ethernet"
    if "bluetooth" in lower:
        return "Bluetooth"
    return "Network"


def _classify_usable_address(family: int, address: str | None) -> tuple[bool, bool]:
    """Returns (is_usable_ipv4, is_usable_ipv6) excluding loopback and link-local addresses."""
    if not address:
        return False, False
    clean = address.split("%", 1)[0].strip().lower()
    if family == socket.AF_INET:
        if clean.startswith("127.") or clean.startswith("169.254.") or clean == "0.0.0.0":
            return False, False
        return True, False
    if family == socket.AF_INET6:
        if clean == "::1" or clean == "::" or clean.startswith("fe80:"):
            return False, False
        return False, True
    return False, False


def select_active_adapter(counters: dict | None = None) -> tuple[str, str, int, bool]:
    """Returns (adapter_name, connection_type, link_speed_mbps, is_connected)."""
    global _LAST_ADAPTER_DIAG_SIG, _LAST_ADAPTER_DIAG_MONO

    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
    except Exception:
        logger.exception("Failed to query network interfaces via psutil")
        return "Disconnected", "None", 0, False

    detected_diag: list[tuple[str, bool, int, str, bool, bool, str]] = []
    candidates: list[tuple[int, int, int, int, str, str, int]] = []
    for name, st in stats.items():
        lower = name.lower()
        ctype = infer_connection_type(name)
        has_ipv4 = False
        has_ipv6 = False
        for a in addrs.get(name, []):
            v4, v6 = _classify_usable_address(a.family, a.address)
            has_ipv4 = has_ipv4 or v4
            has_ipv6 = has_ipv6 or v6

        if not st.isup:
            detected_diag.append((name, False, int(st.speed or 0), ctype, has_ipv4, has_ipv6, "down"))
            continue
        if "loopback" in lower or lower == "lo":
            detected_diag.append((name, True, int(st.speed or 0), ctype, has_ipv4, has_ipv6, "loopback"))
            continue
        if not (has_ipv4 or has_ipv6):
            detected_diag.append((name, True, int(st.speed or 0), ctype, False, False, "no_usable_ip"))
            continue

        detected_diag.append((name, True, int(st.speed or 0), ctype, has_ipv4, has_ipv6, "candidate"))
        type_priority = _TYPE_PRIORITY.get(ctype, 2)
        has_traffic = 0
        if counters and name in counters:
            c = counters[name]
            if (getattr(c, "bytes_recv", 0) + getattr(c, "bytes_sent", 0)) > 0:
                has_traffic = 1
        ipv4_score = 1 if has_ipv4 else 0
        speed = int(st.speed or 0)
        candidates.append((type_priority, has_traffic, ipv4_score, speed, name, ctype, speed))

    if not candidates:
        selected = ("Disconnected", "None", 0, False)
        reason = "no_up_candidates_with_usable_ip"
    else:
        candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]), reverse=True)
        top = candidates[0]
        _, _, _, _, name, ctype, speed = top
        selected = (name, ctype, speed, True)
        reason = (
            f"highest_rank(candidates={len(candidates)}, type_priority={top[0]}, "
            f"has_traffic={top[1]}, has_ipv4={top[2]}, speed_mbps={top[3]})"
        )

    now_mono = time.monotonic()
    diag_sig = (tuple(sorted(detected_diag)), selected, reason)
    if diag_sig != _LAST_ADAPTER_DIAG_SIG or (now_mono - _LAST_ADAPTER_DIAG_MONO) >= 30.0:
        _LAST_ADAPTER_DIAG_SIG = diag_sig
        _LAST_ADAPTER_DIAG_MONO = now_mono
        logger.info(
            "Detected adapters: %s",
            [
                {
                    "name": d[0],
                    "up": d[1],
                    "speed_mbps": d[2],
                    "type": d[3],
                    "usable_ipv4": d[4],
                    "usable_ipv6": d[5],
                    "status": d[6],
                }
                for d in sorted(detected_diag, key=lambda x: x[0])
            ],
        )
        logger.info(
            "Selected adapter: name=%r type=%s speed=%dMbps connected=%s reason=%s",
            selected[0],
            selected[1],
            selected[2],
            selected[3],
            reason,
        )

    return selected


class NetworkEngineWorker(QObject):
    """Background counter sampler emitting thread-safe telemetry snapshots."""

    snapshot_ready = Signal(object)

    _ADAPTER_CACHE_TTL_SEC = 5.0

    def __init__(
        self,
        initial_total_rx: int = 0,
        initial_total_tx: int = 0,
        interval_ms: int = 1000,
    ) -> None:
        super().__init__()
        self._running = False
        self._stop_event = threading.Event()
        self._interval_ms = max(250, interval_ms)
        self._total_rx = initial_total_rx
        self._total_tx = initial_total_tx
        self._session_rx = 0
        self._session_tx = 0
        self._start_mono = time.monotonic()
        self._last_counter_keys: tuple[str, ...] | None = None
        self._last_match_sig: tuple[str, bool, bool] | None = None
        self._last_mismatch_mono: float = 0.0
        self._cached_adapter: tuple[str, str, int, bool] | None = None
        self._cached_adapter_mono: float = 0.0
        self._selected_adapter_override: str | None = None

    def set_interval_ms(self, interval_ms: int) -> None:
        self._interval_ms = max(250, interval_ms)

    def set_selected_adapter(self, adapter_name: str | None) -> None:
        """Selects a specific adapter to monitor, or None/'' for automatic selection."""
        clean = (adapter_name or "").strip() or None
        if clean != self._selected_adapter_override:
            self._selected_adapter_override = clean
            self._cached_adapter = None

    def stop(self) -> None:
        self._running = False
        self._stop_event.set()

    @staticmethod
    def _read_counters() -> dict | None:
        try:
            return psutil.net_io_counters(pernic=True)
        except Exception:
            logger.exception("Failed to read psutil.net_io_counters")
            return None

    def _resolve_active_adapter(self, counters: dict | None, now_mono: float) -> tuple[str, str, int, bool]:
        if self._selected_adapter_override:
            name = self._selected_adapter_override
            if counters is not None and name in counters:
                ctype = infer_connection_type(name)
                if (
                    self._cached_adapter is not None
                    and self._cached_adapter[0] == name
                    and (now_mono - self._cached_adapter_mono) < self._ADAPTER_CACHE_TTL_SEC
                ):
                    return self._cached_adapter
                speed = 0
                is_up = True
                try:
                    st = psutil.net_if_stats().get(name)
                    if st is not None:
                        speed = int(st.speed or 0)
                        is_up = bool(st.isup)
                except Exception:
                    pass
                self._cached_adapter = (name, ctype, speed, is_up)
                self._cached_adapter_mono = now_mono
                return self._cached_adapter

        keys = tuple(sorted(counters.keys())) if counters is not None else None
        cache_valid = (
            self._cached_adapter is not None
            and self._cached_adapter[3] is True
            and (now_mono - self._cached_adapter_mono) < self._ADAPTER_CACHE_TTL_SEC
            and keys == self._last_counter_keys
            and (counters is None or self._cached_adapter[0] in counters)
        )
        if cache_valid and self._cached_adapter is not None:
            return self._cached_adapter

        selected = select_active_adapter(counters)
        self._cached_adapter = selected
        self._cached_adapter_mono = now_mono
        return selected

    def _log_counter_keys(self, counters: dict | None, adapter_name: str, connected: bool) -> None:
        if counters is None:
            return
        keys = tuple(sorted(counters.keys()))
        if keys != self._last_counter_keys:
            self._last_counter_keys = keys
            logger.info("net_io_counters(pernic=True) keys (%d): %s", len(keys), list(keys))

        matched = adapter_name in counters if connected else False
        match_sig = (adapter_name, connected, matched)
        if connected and not matched:
            now_mono = time.monotonic()
            if match_sig != self._last_match_sig or (now_mono - self._last_mismatch_mono) >= 15.0:
                self._last_match_sig = match_sig
                self._last_mismatch_mono = now_mono
                logger.warning(
                    "Counter key match=False: selected=%r not found in net_io_counters() keys=%s",
                    adapter_name,
                    list(keys),
                )
        elif match_sig != self._last_match_sig:
            self._last_match_sig = match_sig
            logger.info(
                "Counter key match=%s for selected adapter=%r (connected=%s)",
                matched,
                adapter_name,
                connected,
            )

    def _build_snapshot(
        self,
        connected: bool,
        adapter_name: str,
        ctype: str,
        link_speed: int,
        rx_bps: float,
        tx_bps: float,
        uptime_seconds: int,
        adapter_speeds: dict[str, tuple[float, float]] | None = None,
    ) -> TelemetrySnapshot:
        return TelemetrySnapshot(
            connected=connected,
            adapter_name=adapter_name,
            connection_type=ctype,
            link_speed_mbps=link_speed,
            rx_bps=rx_bps,
            tx_bps=tx_bps,
            session_rx_bytes=self._session_rx,
            session_tx_bytes=self._session_tx,
            total_rx_bytes=self._total_rx,
            total_tx_bytes=self._total_tx,
            uptime_seconds=uptime_seconds,
            adapter_speeds=adapter_speeds or {},
        )

    def run(self) -> None:
        self._stop_event.clear()
        self._running = True
        logger.info("NetworkEngineWorker started (interval=%dms)", self._interval_ms)

        prev_counters = self._read_counters()
        prev_time = time.monotonic()

        adapter_name, ctype, link_speed, connected = self._resolve_active_adapter(prev_counters, prev_time)
        self._log_counter_keys(prev_counters, adapter_name, connected)
        initial_snap = self._build_snapshot(connected, adapter_name, ctype, link_speed, 0.0, 0.0, 0)
        logger.info(
            "Emitting initial snapshot_ready: adapter=%r connected=%s speed=%dMbps",
            adapter_name,
            connected,
            link_speed,
        )
        self.snapshot_ready.emit(initial_snap)

        tick = 0
        while self._running:
            sleep_sec = self._interval_ms / 1000.0
            if self._stop_event.wait(sleep_sec) or not self._running:
                break

            tick += 1
            now = time.monotonic()
            elapsed = max(now - prev_time, 0.001)
            curr_counters = self._read_counters()
            adapter_name, ctype, link_speed, connected = self._resolve_active_adapter(curr_counters, now)
            self._log_counter_keys(curr_counters, adapter_name, connected)

            rx_bps = 0.0
            tx_bps = 0.0
            delta_rx = 0
            delta_tx = 0
            curr_rx = 0
            curr_tx = 0
            adapter_speeds: dict[str, tuple[float, float]] = {}

            if curr_counters is None:
                # Failed counter read: reset baseline so recovery won't spike, emit 0 speeds
                prev_counters = None
            elif prev_counters is None:
                # First successful read after a failure: establish baseline cleanly
                prev_counters = curr_counters
                prev_time = now
            else:
                # Compute per-adapter speeds without double-counting totals
                for nic_name, curr_nic in curr_counters.items():
                    if "loopback" in nic_name.lower() or nic_name.lower() == "lo":
                        continue
                    prev_nic = prev_counters.get(nic_name)
                    if prev_nic is not None:
                        d_rx = max(0, int(curr_nic.bytes_recv) - int(prev_nic.bytes_recv))
                        d_tx = max(0, int(curr_nic.bytes_sent) - int(prev_nic.bytes_sent))
                        adapter_speeds[nic_name] = (d_rx / elapsed, d_tx / elapsed)

                if connected and adapter_name in curr_counters:
                    curr = curr_counters[adapter_name]
                    curr_rx = int(curr.bytes_recv)
                    curr_tx = int(curr.bytes_sent)
                    prev = prev_counters.get(adapter_name)
                    if prev is not None:
                        delta_rx = max(0, curr.bytes_recv - prev.bytes_recv)
                        delta_tx = max(0, curr.bytes_sent - prev.bytes_sent)
                        rx_bps = delta_rx / elapsed
                        tx_bps = delta_tx / elapsed
                        self._session_rx += delta_rx
                        self._session_tx += delta_tx
                        self._total_rx += delta_rx
                        self._total_tx += delta_tx
                prev_counters = curr_counters
                prev_time = now

            uptime_sec = int(now - self._start_mono)
            if tick <= 2 or tick % 30 == 0:
                logger.info(
                    "Telemetry tick=%d adapter=%r connected=%s curr_rx=%d curr_tx=%d "
                    "delta_rx=%d delta_tx=%d elapsed=%.3fs rx_bps=%.1f tx_bps=%.1f uptime=%ds",
                    tick,
                    adapter_name,
                    connected,
                    curr_rx,
                    curr_tx,
                    delta_rx,
                    delta_tx,
                    elapsed,
                    rx_bps,
                    tx_bps,
                    uptime_sec,
                )

            self.snapshot_ready.emit(
                self._build_snapshot(
                    connected,
                    adapter_name,
                    ctype,
                    link_speed,
                    rx_bps,
                    tx_bps,
                    uptime_sec,
                    adapter_speeds=adapter_speeds,
                )
            )

        logger.info("NetworkEngineWorker stopped")


class NetworkEngine(QObject):
    """Manages the NetworkEngineWorker on a dedicated QThread."""

    snapshot_ready = Signal(object)

    def __init__(self, initial_total_rx: int = 0, initial_total_tx: int = 0, interval_ms: int = 1000) -> None:
        super().__init__()
        self._thread = QThread(self)
        self._worker = NetworkEngineWorker(initial_total_rx, initial_total_tx, interval_ms)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.snapshot_ready.connect(self.snapshot_ready)

    def start(self) -> None:
        if not self._thread.isRunning():
            self._thread.start()

    def set_interval_ms(self, interval_ms: int) -> None:
        self._worker.set_interval_ms(interval_ms)

    def set_selected_adapter(self, adapter_name: str | None) -> None:
        self._worker.set_selected_adapter(adapter_name)

    def stop(self) -> None:
        self._worker.stop()
        if self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(3000)