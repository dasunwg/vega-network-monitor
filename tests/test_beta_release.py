from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.core.app_controller import load_installed_version
from src.core.update_manager import UpdateManager, UpdateState, is_newer_version
from src.services.github_service import GitHubService, UpdateChannel
from src.services.verification_service import TRUSTED_PUBLIC_KEY_B64, VerificationService
from src.storage.database import DatabaseManager
from src.storage.settings_manager import SettingsManager

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from build_release import to_numeric_windows_version  # noqa: E402
from sign_manifest import sign_release_manifest  # noqa: E402


def _make_release(tag: str, prerelease: bool, installer_name: str | None = None) -> dict:
    ver = tag.lstrip("vV")
    exe_name = installer_name or f"Vega-Setup-{ver}.exe"
    return {
        "tag_name": tag,
        "name": f"VEGA {ver}",
        "published_at": "2026-12-14T10:00:00Z",
        "body": f"Release {ver}",
        "prerelease": prerelease,
        "draft": False,
        "assets": [
            {
                "name": exe_name,
                "browser_download_url": f"https://example.com/{exe_name}",
                "size": 1024,
                "content_type": "application/octet-stream",
            },
            {
                "name": "manifest.json",
                "browser_download_url": "https://example.com/manifest.json",
                "size": 256,
                "content_type": "application/json",
            },
        ],
    }


def test_beta_semantic_version_ordering() -> None:
    assert is_newer_version("1.1.1", "2.0.0-beta.1") is True
    assert is_newer_version("2.0.0-beta.1", "2.0.0-beta.2") is True
    assert is_newer_version("2.0.0-beta.2", "2.0.0") is True
    assert is_newer_version("2.0.0-beta.1", "v2.0.0-beta.2") is True
    assert is_newer_version("2.0.0-beta.1", "1.1.1") is False
    assert is_newer_version("2.0.0", "2.0.0-beta.2") is False
    assert is_newer_version("2.0.0-beta.1", "2.0.0-beta.1") is False


def test_channel_filtering_for_v2_beta_1() -> None:
    svc = GitHubService("dasunwg", "vega-network-monitor")
    releases_payload = [
        _make_release("v2.0.0-beta.1", prerelease=True),
        _make_release("v1.1.1", prerelease=False),
    ]

    with patch("src.services.github_service.requests.get") as mock_get:
        resp_all = MagicMock()
        resp_all.status_code = 200
        resp_all.json.return_value = releases_payload

        resp_latest = MagicMock()
        resp_latest.status_code = 200
        resp_latest.json.return_value = _make_release("v1.1.1", prerelease=False)

        mock_get.side_effect = lambda url, **kw: resp_latest if url.endswith("/releases/latest") else resp_all

        stable = svc.fetch_latest_release(UpdateChannel.STABLE)
        assert stable.version == "1.1.1"
        assert stable.prerelease is False

        dev = svc.fetch_latest_release(UpdateChannel.DEVELOPER)
        assert dev.version == "2.0.0-beta.1"
        assert dev.prerelease is True
        installer = dev.find_installer_asset()
        assert installer is not None
        assert installer.name == "Vega-Setup-2.0.0-beta.1.exe"
        manifest = dev.find_manifest_asset()
        assert manifest is not None
        assert manifest.name == "manifest.json"


def test_v1_1_1_updates_to_v2_beta_only_on_developer_channel(tmp_path: Path) -> None:
    settings_stable = SettingsManager(tmp_path / "settings_stable.json")
    settings_stable.set("update_channel", "stable")
    db = DatabaseManager(tmp_path / "vega.db")

    um_stable = UpdateManager("1.1.1", settings_stable, db)
    with patch.object(
        um_stable.github,
        "fetch_latest_release",
        return_value=GitHubService._parse_release(_make_release("v1.1.1", prerelease=False)),
    ):
        um_stable._run_check()
    assert um_stable.current_snapshot().state == UpdateState.UP_TO_DATE

    settings_dev = SettingsManager(tmp_path / "settings_dev.json")
    settings_dev.set("update_channel", "developer")
    um_dev = UpdateManager("1.1.1", settings_dev, db)
    with patch.object(
        um_dev.github,
        "fetch_latest_release",
        return_value=GitHubService._parse_release(_make_release("v2.0.0-beta.1", prerelease=True)),
    ):
        um_dev._run_check()
    snap = um_dev.current_snapshot()
    assert snap.state == UpdateState.UPDATE_AVAILABLE
    assert snap.latest_version == "2.0.0-beta.1"


def test_sign_and_verify_beta_manifest_round_trip(tmp_path: Path) -> None:
    priv = Ed25519PrivateKey.generate()
    priv_b64 = base64.b64encode(
        priv.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode("ascii")
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    ).decode("ascii")

    installer = tmp_path / "Vega-Setup-2.0.0-beta.1.exe"
    installer.write_bytes(b"VEGA-BETA-INSTALLER-PAYLOAD")
    manifest_path = tmp_path / "manifest.json"

    sign_release_manifest(installer, "2.0.0-beta.1", priv_b64, manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["payload"]["version"] == "2.0.0-beta.1"
    assert manifest["payload"]["filename"] == "Vega-Setup-2.0.0-beta.1.exe"
    assert manifest["payload"]["size"] == len(b"VEGA-BETA-INSTALLER-PAYLOAD")

    verifier = VerificationService(public_key_b64=pub_b64)
    res = verifier.verify_installer(installer, manifest_path, "2.0.0-beta.1")
    assert res.valid is True
    assert res.signature_valid is True


def test_beta_version_consistency_and_windows_numeric_metadata() -> None:
    root = Path(__file__).resolve().parents[1]
    version_txt = (root / "version.txt").read_text(encoding="utf-8").strip()
    assert version_txt == "2.0.0-beta.1"
    assert load_installed_version() == "2.0.0-beta.1"

    iss_text = (root / "installer" / "vega.iss").read_text(encoding="utf-8")
    assert '#define MyAppVersion "2.0.0-beta.1"' in iss_text
    assert '#define MyNumericVersion "2.0.0.0"' in iss_text
    assert "VersionInfoVersion={#MyNumericVersion}" in iss_text
    assert "OutputBaseFilename=Vega-Setup-{#MyAppVersion}" in iss_text

    assert to_numeric_windows_version("2.0.0-beta.1") == "2.0.0.0"
    assert to_numeric_windows_version("v2.0.0-beta.2") == "2.0.0.0"
    assert to_numeric_windows_version("2.0.0") == "2.0.0.0"

    assert TRUSTED_PUBLIC_KEY_B64 == "HX4C36UB3UqdENgQ+xG7yykOGSXZq0qtSZoOQAFDlNI="


_QT_APP = None


def test_independent_timer_lifecycles_in_app_controller(tmp_path: Path) -> None:
    global _QT_APP
    from PySide6.QtWidgets import QApplication
    from src.core.app_controller import AppController

    _QT_APP = QApplication.instance() or QApplication([])

    with patch("src.core.app_controller.get_app_data_dir", return_value=tmp_path), patch(
        "src.storage.settings_manager.get_app_data_dir", return_value=tmp_path
    ):
        ctrl = AppController()
        with patch.object(ctrl.engine, "start"), patch.object(ctrl.engine, "stop"), patch.object(
            ctrl.details_service, "refresh_adapters"
        ), patch.object(ctrl.process_service, "refresh"):
            ctrl.start(check_updates=False)
            QApplication.processEvents()
            assert ctrl._latency_timer.isActive() is True
            assert ctrl._prune_timer.isActive() is True
            assert ctrl._details_timer.isActive() is False
            assert ctrl._processes_timer.isActive() is False

            # Activating processes tab must not stop latency timer
            ctrl.set_processes_polling_active(True)
            assert ctrl._processes_timer.isActive() is True
            assert ctrl._latency_timer.isActive() is True
            assert ctrl._details_timer.isActive() is False

            # Switching details polling off must not stop processes or latency timers
            ctrl.set_details_polling_active(False)
            assert ctrl._details_timer.isActive() is False
            assert ctrl._processes_timer.isActive() is True
            assert ctrl._latency_timer.isActive() is True

            # Activating details tab must not stop processes or latency timers
            ctrl.set_details_polling_active(True)
            assert ctrl._details_timer.isActive() is True
            assert ctrl._processes_timer.isActive() is True
            assert ctrl._latency_timer.isActive() is True

            # Leaving processes tab stops ONLY processes timer
            ctrl.set_processes_polling_active(False)
            assert ctrl._processes_timer.isActive() is False
            assert ctrl._details_timer.isActive() is True
            assert ctrl._latency_timer.isActive() is True

            ctrl.shutdown()
            assert ctrl._details_timer.isActive() is False
            assert ctrl._processes_timer.isActive() is False
            assert ctrl._latency_timer.isActive() is False
            assert ctrl._prune_timer.isActive() is False


def test_update_scenarios_a_through_e(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "vega.db")
    rel_111 = _make_release("v1.1.1", prerelease=False)
    rel_200_b1 = _make_release("v2.0.0-beta.1", prerelease=True)
    rel_200_b2 = _make_release("v2.0.0-beta.2", prerelease=True)
    rel_200 = _make_release("v2.0.0", prerelease=False)

    def _run_with_releases(installed: str, channel: str, releases: list[dict]) -> UpdateManager:
        s = SettingsManager(tmp_path / f"settings_{installed}_{channel}.json")
        s.set("update_channel", channel)
        um = UpdateManager(installed, s, db)
        with patch("src.services.github_service.requests.get") as mock_get:
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = releases
            mock_get.return_value = resp
            um._run_check()
        return um

    # Scenario A: Stable 1.1.1 ignores 2.0.0-beta.1
    um_a = _run_with_releases("1.1.1", "stable", [rel_200_b1, rel_111])
    assert um_a.current_snapshot().state == UpdateState.UP_TO_DATE
    assert um_a.current_snapshot().latest_version == "1.1.1"

    # Scenario B: Developer 1.1.1 receives 2.0.0-beta.1
    um_b = _run_with_releases("1.1.1", "developer", [rel_200_b1, rel_111])
    assert um_b.current_snapshot().state == UpdateState.UPDATE_AVAILABLE
    assert um_b.current_snapshot().latest_version == "2.0.0-beta.1"

    # Scenario C: Developer 2.0.0-beta.1 receives 2.0.0-beta.2
    um_c = _run_with_releases("2.0.0-beta.1", "developer", [rel_200_b2, rel_200_b1])
    assert um_c.current_snapshot().state == UpdateState.UPDATE_AVAILABLE
    assert um_c.current_snapshot().latest_version == "2.0.0-beta.2"

    # Scenario D & E: Both Stable and Developer 2.0.0-beta.1 receive 2.0.0
    for ch in ("stable", "developer"):
        um_de = _run_with_releases("2.0.0-beta.1", ch, [rel_200, rel_200_b2, rel_200_b1])
        assert um_de.current_snapshot().state == UpdateState.UPDATE_AVAILABLE
        assert um_de.current_snapshot().latest_version == "2.0.0"
