from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.core.update_manager import UpdateManager, UpdateState, is_newer_version
from src.services.github_service import GitHubRelease, GitHubService, GitHubServiceError, ReleaseAsset, UpdateChannel
from src.storage.database import DatabaseManager
from src.storage.settings_manager import SettingsManager


def _make_release_payload(tag: str, prerelease: bool = False, draft: bool = False) -> dict:
    return {
        "tag_name": tag,
        "name": f"VEGA {tag}",
        "published_at": "2026-12-12T00:00:00Z",
        "body": f"Release {tag}",
        "prerelease": prerelease,
        "draft": draft,
        "assets": [
            {
                "name": f"Vega-Setup-{tag.lstrip('vV')}.exe",
                "browser_download_url": f"https://example.com/Vega-Setup-{tag.lstrip('vV')}.exe",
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


def test_stable_and_developer_release_filtering() -> None:
    releases_json = [
        _make_release_payload("v1.1.2-beta.1", prerelease=True, draft=True),   # draft: always ignored
        _make_release_payload("v1.1.1-beta.2", prerelease=True, draft=False),
        _make_release_payload("v1.1.1-beta.1", prerelease=True, draft=False),
        _make_release_payload("v1.1.0", prerelease=False, draft=False),
    ]
    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = releases_json

    svc = GitHubService("dasunwg", "vega-network-monitor")
    with patch("src.services.github_service.requests.get", return_value=mock_resp):
        stable = svc.fetch_latest_release(UpdateChannel.STABLE)
        assert stable.version == "1.1.0"
        assert stable.prerelease is False

        dev = svc.fetch_latest_release(UpdateChannel.DEVELOPER)
        assert dev.version == "1.1.1-beta.2"
        assert dev.prerelease is True


def test_semver_prerelease_and_beta_to_stable_transitions() -> None:
    assert is_newer_version("1.1.0", "1.1.1-beta.1") is True
    assert is_newer_version("1.1.1-beta.1", "1.1.1-beta.2") is True
    assert is_newer_version("1.1.1-beta.2", "1.1.1") is True
    assert is_newer_version("1.1.1", "1.1.1-beta.2") is False
    assert is_newer_version("1.1.1-beta.1", "1.1.0") is False


def test_channel_persistence_and_v1_1_0_compatibility(tmp_path: Path) -> None:
    # Existing v1.1.0 settings file without update_channel defaults to stable
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps({"speed_unit": "MB/s", "github_owner": "dasunwg"}), encoding="utf-8")
    mgr = SettingsManager(settings_path)
    assert mgr.get("update_channel") == "stable"
    assert mgr.get("speed_unit") == "MB/s"

    # Switching to developer persists across reloads
    db = DatabaseManager(tmp_path / "vega.db")
    um = UpdateManager("1.1.0", mgr, db)
    assert um.channel == UpdateChannel.STABLE

    with patch.object(um, "check_for_updates") as mock_check:
        um.set_channel("developer", trigger_check=True)
        mock_check.assert_called_once()
    assert mgr.get("update_channel") == "developer"

    reloaded = SettingsManager(settings_path)
    assert reloaded.get("update_channel") == "developer"


def test_invalid_or_missing_release_metadata() -> None:
    svc = GitHubService("dasunwg", "vega-network-monitor")

    # Non-list payload
    bad_resp = MagicMock(status_code=200)
    bad_resp.json.return_value = {"unexpected": True}
    with patch("src.services.github_service.requests.get", return_value=bad_resp):
        try:
            svc.fetch_latest_release(UpdateChannel.STABLE)
            assert False, "Expected GitHubServiceError"
        except GitHubServiceError:
            pass

    # Only prereleases exist -> Stable channel must reject
    beta_only = MagicMock(status_code=200)
    beta_only.json.return_value = [_make_release_payload("v1.1.1-beta.1", prerelease=True)]
    with patch("src.services.github_service.requests.get", return_value=beta_only):
        try:
            svc.fetch_latest_release(UpdateChannel.STABLE)
            assert False, "Expected GitHubServiceError when no stable release exists"
        except GitHubServiceError as exc:
            assert "stable" in str(exc).lower()


def test_update_manager_rejects_unverified_installer_and_cleans_up(tmp_path: Path) -> None:
    settings = SettingsManager(tmp_path / "settings.json")
    db = DatabaseManager(tmp_path / "vega.db")
    um = UpdateManager("1.1.0", settings, db)
    um._updates_dir = tmp_path / "updates"
    um._updates_dir.mkdir(parents=True, exist_ok=True)

    release = GitHubRelease(
        tag_name="v1.1.1-beta.1",
        version="1.1.1-beta.1",
        name="VEGA 1.1.1-beta.1",
        published_at="2026-12-12T00:00:00Z",
        body="Beta",
        prerelease=True,
        draft=False,
        assets=[
            ReleaseAsset("Vega-Setup-1.1.1-beta.1.exe", "https://example.com/setup.exe", 12, "application/octet-stream"),
            ReleaseAsset("manifest.json", "https://example.com/manifest.json", 50, "application/json"),
        ],
    )
    um._current_release = release

    def _fake_download(url: str, dest: Path, *_args, **_kwargs) -> Path:
        if dest.name == "manifest.json":
            dest.write_text('{"payload": {"version": "1.1.1-beta.1", "sha256": "bad", "size": 12}, "signature": "bad"}', encoding="utf-8")
        else:
            dest.write_bytes(b"fake-binary!")
        return dest

    with patch.object(um.downloader, "download_file", side_effect=_fake_download):
        um._run_download_and_verify(release.assets[0], release.assets[1])

    assert um.current_snapshot().state == UpdateState.FAILED
    assert um.current_snapshot().installer_path is None
    assert not (um._updates_dir / "Vega-Setup-1.1.1-beta.1.exe").exists()
    assert not (um._updates_dir / "manifest.json").exists()
