from __future__ import annotations

import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.services.download_service import DownloadCancelled, DownloadError, DownloadService
from src.services.github_service import GitHubRelease, GitHubService, GitHubServiceError, ReleaseAsset


def test_find_installer_asset_prioritizes_vega_setup() -> None:
    release = GitHubRelease(
        tag_name="v1.1.0",
        version="1.1.0",
        name="VEGA 1.1.0",
        published_at="2026-12-12T00:00:00Z",
        body="Bug fixes",
        prerelease=False,
        draft=False,
        assets=[
            ReleaseAsset("other-tool.exe", "https://example.com/other.exe", 100, "application/octet-stream"),
            ReleaseAsset("Vega-Setup-1.1.0.exe", "https://example.com/Vega-Setup-1.1.0.exe", 5000, "application/octet-stream"),
            ReleaseAsset("manifest.json", "https://example.com/manifest.json", 250, "application/json"),
        ],
    )
    asset = release.find_installer_asset()
    assert asset is not None
    assert asset.name == "Vega-Setup-1.1.0.exe"


def test_github_service_ignores_prerelease() -> None:
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"tag_name": "v1.2.0-rc1", "prerelease": True, "draft": False, "assets": []}

    with patch("src.services.github_service.requests.get", return_value=mock_resp):
        svc = GitHubService("OWNER", "REPO")
        try:
            svc.fetch_latest_stable_release()
            assert False, "Expected GitHubServiceError for prerelease"
        except GitHubServiceError as exc:
            assert "prerelease" in str(exc).lower()


def test_download_service_streams_and_enforces_https(tmp_path: Path) -> None:
    svc = DownloadService(chunk_size=4)
    try:
        svc.download_file("http://insecure.example.com/file.exe", tmp_path / "file.exe")
        assert False, "Expected DownloadError for HTTP URL"
    except DownloadError:
        pass

    mock_resp = MagicMock()
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = False
    mock_resp.headers = {"Content-Length": "12"}
    mock_resp.iter_content.return_value = [b"abcd", b"efgh", b"ijkl"]

    progress_events = []
    with patch("src.services.download_service.requests.get", return_value=mock_resp):
        dest = svc.download_file(
            "https://example.com/Vega-Setup-1.1.0.exe",
            tmp_path / "Vega-Setup-1.1.0.exe",
            on_progress=progress_events.append,
        )
    assert dest.read_bytes() == b"abcdefghijkl"
    assert len(progress_events) >= 1


def test_download_service_cancellation(tmp_path: Path) -> None:
    svc = DownloadService(chunk_size=4)
    cancel = threading.Event()
    cancel.set()

    mock_resp = MagicMock()
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = False
    mock_resp.headers = {"Content-Length": "8"}
    mock_resp.iter_content.return_value = [b"abcd", b"efgh"]

    with patch("src.services.download_service.requests.get", return_value=mock_resp):
        try:
            svc.download_file("https://example.com/file.exe", tmp_path / "file.exe", cancel_event=cancel)
            assert False, "Expected DownloadCancelled"
        except DownloadCancelled:
            assert not (tmp_path / "file.exe").exists()


def test_download_service_rejects_incomplete_or_empty_download(tmp_path: Path) -> None:
    svc = DownloadService(chunk_size=4)

    # Truncated stream (Content-Length 12, only 4 bytes received)
    mock_truncated = MagicMock()
    mock_truncated.__enter__.return_value = mock_truncated
    mock_truncated.__exit__.return_value = False
    mock_truncated.headers = {"Content-Length": "12"}
    mock_truncated.iter_content.return_value = [b"abcd"]

    dest = tmp_path / "Vega-Setup-1.1.0.exe"
    with patch("src.services.download_service.requests.get", return_value=mock_truncated):
        try:
            svc.download_file("https://example.com/Vega-Setup-1.1.0.exe", dest)
            assert False, "Expected DownloadError for truncated download"
        except DownloadError as exc:
            assert "incomplete" in str(exc).lower()
            assert not dest.exists()
            assert not dest.with_suffix(dest.suffix + ".part").exists()

    # Empty stream
    mock_empty = MagicMock()
    mock_empty.__enter__.return_value = mock_empty
    mock_empty.__exit__.return_value = False
    mock_empty.headers = {}
    mock_empty.iter_content.return_value = []

    with patch("src.services.download_service.requests.get", return_value=mock_empty):
        try:
            svc.download_file("https://example.com/Vega-Setup-1.1.0.exe", dest)
            assert False, "Expected DownloadError for empty download"
        except DownloadError as exc:
            assert "empty" in str(exc).lower()
            assert not dest.exists()
