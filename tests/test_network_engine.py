from __future__ import annotations

import socket
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src.core.network_details import AdapterInfo, collect_adapters
from src.core.network_engine import NetworkEngineWorker, infer_connection_type, select_active_adapter
from src.ui.network_details import NetworkDetailsPage
from src.ui.overview import OverviewPage, format_bit_speed


def test_infer_connection_type() -> None:
    assert infer_connection_type("Wi-Fi") == "Wi-Fi"
    assert infer_connection_type("Intel(R) Wi-Fi 6E AX211") == "Wi-Fi"
    assert infer_connection_type("Ethernet") == "Ethernet"
    assert infer_connection_type("Tailscale") == "Virtual"
    assert infer_connection_type("vEthernet (WSL)") == "Virtual"
    assert infer_connection_type("vEthernet (Default Switch)") == "Virtual"
    assert infer_connection_type("VMware Network Adapter VMnet8") == "Virtual"
    assert infer_connection_type("VirtualBox Host-Only Ethernet Adapter") == "Virtual"
    assert infer_connection_type("Hyper-V Virtual Ethernet Adapter") == "Virtual"
    assert infer_connection_type("WireGuard Tunnel") == "Virtual"
    assert infer_connection_type("OpenVPN TAP-Windows6") == "Virtual"
    assert infer_connection_type("Bluetooth PAN") == "Bluetooth"


def test_select_active_adapter_prefers_connected_physical() -> None:
    fake_stats = {
        "Loopback Pseudo-Interface 1": SimpleNamespace(isup=True, speed=1000),
        "Wi-Fi": SimpleNamespace(isup=True, speed=1200),
        "Ethernet": SimpleNamespace(isup=False, speed=0),
        "Tailscale": SimpleNamespace(isup=True, speed=100),
    }
    fake_addrs = {
        "Loopback Pseudo-Interface 1": [SimpleNamespace(family=socket.AF_INET, address="127.0.0.1")],
        "Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.42")],
        "Ethernet": [],
        "Tailscale": [SimpleNamespace(family=socket.AF_INET, address="100.84.19.12")],
    }
    with patch("src.core.network_engine.psutil.net_if_stats", return_value=fake_stats), patch(
        "src.core.network_engine.psutil.net_if_addrs", return_value=fake_addrs
    ):
        name, ctype, speed, connected = select_active_adapter()
        assert connected is True
        assert name == "Wi-Fi"
        assert ctype == "Wi-Fi"
        assert speed == 1200


def test_select_active_adapter_wifi_beats_vethernet_wsl() -> None:
    fake_stats = {
        "vEthernet (WSL)": SimpleNamespace(isup=True, speed=10000),
        "Wi-Fi": SimpleNamespace(isup=True, speed=866),
    }
    fake_addrs = {
        "vEthernet (WSL)": [SimpleNamespace(family=socket.AF_INET, address="172.24.160.1")],
        "Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.50")],
    }
    with patch("src.core.network_engine.psutil.net_if_stats", return_value=fake_stats), patch(
        "src.core.network_engine.psutil.net_if_addrs", return_value=fake_addrs
    ):
        name, ctype, speed, connected = select_active_adapter()
        assert connected is True
        assert name == "Wi-Fi"
        assert ctype == "Wi-Fi"
        assert speed == 866


def test_select_active_adapter_ethernet_beats_vmware_and_virtualbox() -> None:
    fake_stats = {
        "VMware Network Adapter VMnet8": SimpleNamespace(isup=True, speed=10000),
        "VirtualBox Host-Only Ethernet Adapter": SimpleNamespace(isup=True, speed=1000),
        "Ethernet": SimpleNamespace(isup=True, speed=1000),
    }
    fake_addrs = {
        "VMware Network Adapter VMnet8": [SimpleNamespace(family=socket.AF_INET, address="192.168.198.1")],
        "VirtualBox Host-Only Ethernet Adapter": [SimpleNamespace(family=socket.AF_INET, address="192.168.56.1")],
        "Ethernet": [SimpleNamespace(family=socket.AF_INET, address="10.0.0.15")],
    }
    with patch("src.core.network_engine.psutil.net_if_stats", return_value=fake_stats), patch(
        "src.core.network_engine.psutil.net_if_addrs", return_value=fake_addrs
    ):
        name, ctype, speed, connected = select_active_adapter()
        assert connected is True
        assert name == "Ethernet"
        assert ctype == "Ethernet"
        assert speed == 1000


def test_select_active_adapter_ignores_link_local_ipv6_in_favor_of_usable_ipv4() -> None:
    fake_stats = {
        "Ethernet": SimpleNamespace(isup=True, speed=2500),
        "Wi-Fi": SimpleNamespace(isup=True, speed=866),
    }
    fake_addrs = {
        "Ethernet": [SimpleNamespace(family=socket.AF_INET6, address="fe80::1234:abcd%12")],
        "Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.50")],
    }
    with patch("src.core.network_engine.psutil.net_if_stats", return_value=fake_stats), patch(
        "src.core.network_engine.psutil.net_if_addrs", return_value=fake_addrs
    ):
        name, ctype, speed, connected = select_active_adapter()
        assert connected is True
        assert name == "Wi-Fi"
        assert ctype == "Wi-Fi"


def test_select_active_adapter_ethernet_only() -> None:
    fake_stats = {
        "Ethernet": SimpleNamespace(isup=True, speed=1000),
    }
    fake_addrs = {
        "Ethernet": [SimpleNamespace(family=socket.AF_INET, address="192.168.0.10")],
    }
    with patch("src.core.network_engine.psutil.net_if_stats", return_value=fake_stats), patch(
        "src.core.network_engine.psutil.net_if_addrs", return_value=fake_addrs
    ):
        name, ctype, speed, connected = select_active_adapter()
        assert connected is True
        assert name == "Ethernet"
        assert ctype == "Ethernet"
        assert speed == 1000


def test_select_active_adapter_wifi_only() -> None:
    fake_stats = {
        "Wi-Fi": SimpleNamespace(isup=True, speed=866),
    }
    fake_addrs = {
        "Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.25")],
    }
    with patch("src.core.network_engine.psutil.net_if_stats", return_value=fake_stats), patch(
        "src.core.network_engine.psutil.net_if_addrs", return_value=fake_addrs
    ):
        name, ctype, speed, connected = select_active_adapter()
        assert connected is True
        assert name == "Wi-Fi"
        assert ctype == "Wi-Fi"
        assert speed == 866


def test_select_active_adapter_disconnected() -> None:
    fake_stats = {"Wi-Fi": SimpleNamespace(isup=False, speed=0)}
    fake_addrs = {"Wi-Fi": []}
    with patch("src.core.network_engine.psutil.net_if_stats", return_value=fake_stats), patch(
        "src.core.network_engine.psutil.net_if_addrs", return_value=fake_addrs
    ):
        name, ctype, speed, connected = select_active_adapter()
        assert connected is False
        assert name == "Disconnected"
        assert speed == 0


def test_format_bit_speed_kbps_mbps_hysteresis() -> None:
    # 50,000 B/s = 400 Kbps -> switches from Mbps to Kbps
    txt, unit = format_bit_speed(50_000, "Mbps")
    assert txt == "400.0 Kbps"
    assert unit == "Kbps"

    # 125,000 B/s = 1000 Kbps -> stays in Kbps due to 1100 Kbps upper hysteresis threshold
    txt, unit = format_bit_speed(125_000, "Kbps")
    assert txt == "1000.0 Kbps"
    assert unit == "Kbps"

    # 150,000 B/s = 1200 Kbps -> switches to Mbps
    txt, unit = format_bit_speed(150_000, "Kbps")
    assert txt == "1.2 Mbps"
    assert unit == "Mbps"

    # 118,750 B/s = 950 Kbps -> stays in Mbps due to 900 Kbps lower hysteresis threshold
    txt, unit = format_bit_speed(118_750, "Mbps")
    assert txt == "0.9 Mbps"
    assert unit == "Mbps"

    # Idle 0 B/s -> 0.0 Mbps
    txt, unit = format_bit_speed(0.0, "Mbps")
    assert txt == "0.0 Mbps"
    assert unit == "Mbps"


def test_collect_adapters_prefers_non_link_local_ipv6() -> None:
    fake_stats = {"Wi-Fi": SimpleNamespace(isup=True, speed=866)}
    fake_addrs = {
        "Wi-Fi": [
            SimpleNamespace(family=socket.AF_INET, address="192.168.1.50", netmask="255.255.255.0"),
            SimpleNamespace(family=socket.AF_INET6, address="fe80::1%12", netmask=None),
            SimpleNamespace(family=socket.AF_INET6, address="2001:db8::42", netmask=None),
        ]
    }
    with patch("src.core.network_details.psutil.net_if_stats", return_value=fake_stats), patch(
        "src.core.network_details.psutil.net_if_addrs", return_value=fake_addrs
    ), patch("src.core.network_details.psutil.net_io_counters", return_value={}), patch(
        "src.core.network_details._query_windows_net_config", return_value={}
    ), patch("src.core.network_details._parse_windows_ipconfig", return_value={}):
        adapters = collect_adapters()
        assert len(adapters) == 1
        assert adapters[0].ipv6_address == "2001:db8::42"


def test_network_details_preserves_selected_adapter_across_refresh() -> None:
    _app = QApplication.instance() or QApplication([])
    page = NetworkDetailsPage()
    ad1 = AdapterInfo("Wi-Fi", "Intel Wi-Fi", "Wi-Fi", "Connected", True, 866, "AA:BB", "192.168.1.2", "—", "255.255.255.0", "/24", "192.168.1.1", "1.1.1.1", "8.8.8.8", "Enabled")
    ad2 = AdapterInfo("Ethernet", "Realtek", "Ethernet", "Standby", False, 1000, "CC:DD", "—", "—", "—", "", "—", "—", "—", "Unavailable")
    page.set_adapters([ad1, ad2])
    page._on_row_clicked(1, 0)
    assert page.banner_name.text() == "Ethernet"

    page.set_adapters([ad1, ad2])
    assert page.banner_name.text() == "Ethernet"


def test_overview_chart_unit_labels() -> None:
    _app = QApplication.instance() or QApplication([])
    page = OverviewPage()
    assert page.plot.getAxis("left").labelText == "Mbps"

    page.set_units("MB/s", "GB")
    assert page.plot.getAxis("left").labelText == "MB/s"

    page.set_units("Mbps", "MB")
    assert page.plot.getAxis("left").labelText == "Mbps"


def test_worker_emits_initial_snapshot_and_survives_errors() -> None:
    worker = NetworkEngineWorker(initial_total_rx=100, initial_total_tx=50, interval_ms=250)
    snapshots = []
    worker.snapshot_ready.connect(snapshots.append, Qt.ConnectionType.DirectConnection)

    with patch("src.core.network_engine.psutil.net_io_counters", side_effect=OSError("transient")), patch(
        "src.core.network_engine.select_active_adapter", return_value=("Wi-Fi", "Wi-Fi", 1200, True)
    ):
        t = threading.Thread(target=worker.run, daemon=True)
        t.start()
        time.sleep(0.35)
        worker.stop()
        t.join(timeout=1.0)

    assert len(snapshots) >= 2
    for snap in snapshots:
        assert snap.adapter_name == "Wi-Fi"
        assert snap.rx_bps == 0.0
        assert snap.tx_bps == 0.0
        assert snap.total_rx_bytes == 100
        assert snap.total_tx_bytes == 50


def test_worker_recovers_after_transient_counter_error() -> None:
    worker = NetworkEngineWorker(initial_total_rx=100, initial_total_tx=50, interval_ms=250)
    snapshots = []
    worker.snapshot_ready.connect(snapshots.append, Qt.ConnectionType.DirectConnection)

    c1 = {"Wi-Fi": SimpleNamespace(bytes_recv=1000, bytes_sent=500)}
    c2 = {"Wi-Fi": SimpleNamespace(bytes_recv=3000, bytes_sent=1500)}
    side_effects = [OSError("init fail"), c1, c2, c2]

    with patch("src.core.network_engine.psutil.net_io_counters", side_effect=side_effects), patch(
        "src.core.network_engine.select_active_adapter", return_value=("Wi-Fi", "Wi-Fi", 1200, True)
    ):
        t = threading.Thread(target=worker.run, daemon=True)
        t.start()
        time.sleep(0.65)
        worker.stop()
        t.join(timeout=1.0)

    assert len(snapshots) >= 3
    assert snapshots[0].rx_bps == 0.0
    assert snapshots[-1].total_rx_bytes == 2100
    assert snapshots[-1].total_tx_bytes == 1050
    assert snapshots[-1].rx_bps > 0.0
