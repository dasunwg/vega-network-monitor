from __future__ import annotations

import ipaddress
import json
import locale
import logging
import re
import socket
import subprocess
import sys
import time
from dataclasses import dataclass

import psutil
import requests
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from .network_engine import infer_connection_type, select_active_adapter

logger = logging.getLogger("vega.network_details")

UNAVAILABLE = "Unavailable"


@dataclass(slots=True)
class AdapterInfo:
    name: str
    description: str
    adapter_type: str
    status: str
    is_active_internet: bool
    link_speed_mbps: int | None
    mac_address: str
    ipv4_address: str
    ipv6_address: str
    subnet_mask: str
    prefix_length: str
    default_gateway: str
    primary_dns: str
    secondary_dns: str
    dhcp_status: str


def _netmask_to_prefix(mask: str) -> str:
    try:
        net = ipaddress.IPv4Network(f"0.0.0.0/{mask}", strict=False)
        return f"/{net.prefixlen}"
    except ValueError:
        return ""


def _query_windows_net_config() -> dict[str, dict[str, str | list[str]]]:
    """Queries locale-independent Windows adapter metadata via PowerShell."""
    if sys.platform != "win32":
        return {}
    ps_script = (
        "Get-NetIPConfiguration | ForEach-Object { "
        "$gw = ($_.IPv4DefaultGateway | Select-Object -First 1 -ExpandProperty NextHop); "
        "$dns = @($_.DNSServer | Where-Object { $_.AddressFamily -eq 2 } | "
        "ForEach-Object { $_.ServerAddresses } | Where-Object { $_ }); "
        "$dhcp = (Get-NetIPInterface -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4 "
        "-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Dhcp); "
        "[PSCustomObject]@{ "
        "Alias = $_.InterfaceAlias; "
        "Description = $_.InterfaceDescription; "
        "Gateway = $gw; "
        "Dns = $dns; "
        "Dhcp = [string]$dhcp "
        "} } | ConvertTo-Json -Depth 3 -Compress"
    )
    try:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=creation_flags,
        ).strip()
        if not out:
            return {}
        raw = json.loads(out)
    except Exception:
        logger.warning("PowerShell Get-NetIPConfiguration failed; falling back to ipconfig", exc_info=True)
        return {}

    items = [raw] if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    adapters: dict[str, dict[str, str | list[str]]] = {}
    for entry in items:
        if not isinstance(entry, dict):
            continue
        alias = str(entry.get("Alias") or "").strip()
        if not alias:
            continue
        dns_raw = entry.get("Dns")
        if isinstance(dns_raw, list):
            dns_list = [str(d).strip() for d in dns_raw if d]
        elif isinstance(dns_raw, str) and dns_raw.strip():
            dns_list = [dns_raw.strip()]
        else:
            dns_list = []

        dhcp_raw = str(entry.get("Dhcp") or "").strip().lower()
        if dhcp_raw in ("enabled", "1", "true"):
            dhcp = "Enabled"
        elif dhcp_raw in ("disabled", "0", "false"):
            dhcp = "Disabled"
        else:
            dhcp = UNAVAILABLE

        info: dict[str, str | list[str]] = {"dns": dns_list, "dhcp": dhcp}
        desc = str(entry.get("Description") or "").strip()
        if desc:
            info["description"] = desc
        gw = str(entry.get("Gateway") or "").strip()
        if gw:
            info["gateway"] = gw
        adapters[alias] = info
    return adapters


def _parse_windows_ipconfig() -> dict[str, dict[str, str | list[str]]]:
    """Parses `ipconfig /all` on Windows as fallback for description, gateway, DNS, and DHCP."""
    if sys.platform != "win32":
        return {}
    try:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        encoding = locale.getpreferredencoding(False) or "utf-8"
        out = subprocess.check_output(
            ["ipconfig", "/all"],
            text=True,
            encoding=encoding,
            errors="replace",
            timeout=5,
            creationflags=creation_flags,
        )
    except Exception:
        logger.exception("Failed to run ipconfig /all")
        return {}

    adapters: dict[str, dict[str, str | list[str]]] = {}
    current_name: str | None = None
    in_dns = False

    for raw_line in out.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            in_dns = False
            continue

        if not line.startswith(" ") and line.endswith(":"):
            header = line[:-1]
            match = re.search(r"adapter\s+(.+)$", header, re.IGNORECASE)
            current_name = match.group(1).strip() if match else header.strip()
            adapters[current_name] = {"dns": []}
            in_dns = False
            continue

        if current_name is None:
            continue

        stripped = line.strip()
        if in_dns and re.match(r"^[0-9a-fA-F:\.%]+$", stripped):
            adapters[current_name]["dns"].append(stripped)  # type: ignore[union-attr]
            continue
        in_dns = False

        if ":" in line:
            key, val = line.split(":", 1)
            k = key.strip().lower()
            v = val.strip()
            if "description" in k:
                adapters[current_name]["description"] = v
            elif "dhcp enabled" in k:
                adapters[current_name]["dhcp"] = "Enabled" if v.lower().startswith("yes") else "Disabled"
            elif "default gateway" in k and v:
                adapters[current_name]["gateway"] = v
            elif "dns servers" in k:
                in_dns = True
                if v:
                    adapters[current_name]["dns"].append(v)  # type: ignore[union-attr]
    return adapters


def collect_adapters() -> list[AdapterInfo]:
    """Collects all network adapters and marks unavailable fields explicitly."""
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
    except Exception:
        logger.exception("Failed to enumerate adapters via psutil")
        return []

    counters: dict | None = None
    try:
        counters = psutil.net_io_counters(pernic=True)
    except Exception:
        logger.warning("Failed to read net_io_counters in collect_adapters", exc_info=True)

    win_info = _query_windows_net_config() or _parse_windows_ipconfig()
    active_name, _, _, is_online = select_active_adapter(counters)

    result: list[AdapterInfo] = []
    for name, st in stats.items():
        if "loopback" in name.lower() or name.lower() == "lo":
            continue

        mac = UNAVAILABLE
        ipv4 = UNAVAILABLE
        ipv6_global = UNAVAILABLE
        ipv6_link_local = UNAVAILABLE
        subnet = UNAVAILABLE
        prefix = ""

        for addr in addrs.get(name, []):
            if addr.family == psutil.AF_LINK and addr.address:
                mac = addr.address.replace("-", ":").upper()
            elif addr.family == socket.AF_INET and addr.address:
                ipv4 = addr.address
                if addr.netmask:
                    subnet = addr.netmask
                    prefix = _netmask_to_prefix(addr.netmask)
            elif addr.family == socket.AF_INET6 and addr.address:
                clean_v6 = addr.address.split("%", 1)[0].strip().lower()
                if clean_v6.startswith("fe80:"):
                    if ipv6_link_local == UNAVAILABLE:
                        ipv6_link_local = addr.address
                elif clean_v6 not in ("::1", "::") and ipv6_global == UNAVAILABLE:
                    ipv6_global = addr.address

        ipv6 = ipv6_global if ipv6_global != UNAVAILABLE else ipv6_link_local

        extra = win_info.get(name, {})
        description = str(extra.get("description") or name)
        gateway = str(extra.get("gateway") or UNAVAILABLE)
        dns_list: list[str] = extra.get("dns", [])  # type: ignore[assignment]
        dns1 = dns_list[0] if len(dns_list) > 0 else UNAVAILABLE
        dns2 = dns_list[1] if len(dns_list) > 1 else UNAVAILABLE
        dhcp = str(extra.get("dhcp") or UNAVAILABLE)

        ctype = infer_connection_type(name)
        is_active = is_online and (name == active_name)
        has_usable_ip = ipv4 != UNAVAILABLE or ipv6_global != UNAVAILABLE
        status = "Connected" if st.isup and has_usable_ip else ("Standby" if st.isup else "Disconnected")
        speed = int(st.speed) if (st.isup and st.speed and st.speed > 0) else None

        result.append(
            AdapterInfo(
                name=name,
                description=description,
                adapter_type=ctype,
                status=status,
                is_active_internet=is_active,
                link_speed_mbps=speed,
                mac_address=mac,
                ipv4_address=ipv4,
                ipv6_address=ipv6,
                subnet_mask=subnet,
                prefix_length=prefix,
                default_gateway=gateway,
                primary_dns=dns1,
                secondary_dns=dns2,
                dhcp_status=dhcp,
            )
        )

    result.sort(key=lambda a: (a.is_active_internet, a.status == "Connected", a.link_speed_mbps or 0), reverse=True)
    return result


class _RunnableSignals(QObject):
    adapters_ready = Signal(list)
    public_ip_ready = Signal(str, bool)


class _AdaptersRunnable(QRunnable):
    def __init__(self, signals: _RunnableSignals) -> None:
        super().__init__()
        self.signals = signals

    def run(self) -> None:
        try:
            adapters = collect_adapters()
            self.signals.adapters_ready.emit(adapters)
        except Exception:
            logger.exception("Unhandled error collecting network adapters")
            self.signals.adapters_ready.emit([])


class _PublicIpRunnable(QRunnable):
    def __init__(self, signals: _RunnableSignals) -> None:
        super().__init__()
        self.signals = signals

    def run(self) -> None:
        try:
            resp = requests.get("https://api.ipify.org?format=json", timeout=4.0)
            resp.raise_for_status()
            ip = str(resp.json().get("ip") or UNAVAILABLE)
            self.signals.public_ip_ready.emit(ip, True)
        except requests.RequestException as exc:
            logger.warning("Public IP lookup failed: %s", exc)
            self.signals.public_ip_ready.emit("Unavailable (lookup failed)", False)


class NetworkDetailsService(QObject):
    """Provides non-blocking adapter inventory and rate-limited HTTPS Public IP lookup."""

    adapters_updated = Signal(list)
    public_ip_updated = Signal(str, bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool.globalInstance()
        self._signals = _RunnableSignals(self)
        self._signals.adapters_ready.connect(self._on_adapters_result)
        self._signals.public_ip_ready.connect(self._on_ip_result)
        self._last_public_ip_fetch = 0.0
        self._last_adapters_fetch = 0.0
        self._adapters_in_flight = False
        self._cached_adapters: list[AdapterInfo] = []
        self._cached_public_ip = "Checking..."

    def cached_adapters(self) -> list[AdapterInfo]:
        return list(self._cached_adapters)

    def refresh_adapters(self, force: bool = False) -> None:
        now = time.monotonic()
        if self._adapters_in_flight:
            return
        if not force and self._cached_adapters and (now - self._last_adapters_fetch) < 5.0:
            return
        self._adapters_in_flight = True
        self._last_adapters_fetch = now
        self._pool.start(_AdaptersRunnable(self._signals))

    def _on_adapters_result(self, adapters: list[AdapterInfo]) -> None:
        self._adapters_in_flight = False
        self._cached_adapters = list(adapters)
        self.adapters_updated.emit(adapters)

    def refresh_public_ip(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (now - self._last_public_ip_fetch < 60.0):
            return
        self._last_public_ip_fetch = now
        self._pool.start(_PublicIpRunnable(self._signals))

    def _on_ip_result(self, ip: str, ok: bool) -> None:
        self._cached_public_ip = ip
        self.public_ip_updated.emit(ip, ok)
