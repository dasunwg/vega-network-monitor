from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests


@dataclass(slots=True)
class ReleaseAsset:
    name: str
    download_url: str
    size: int
    content_type: str


@dataclass(slots=True)
class GitHubRelease:
    tag_name: str
    version: str
    name: str
    published_at: str
    body: str
    prerelease: bool
    draft: bool
    assets: list[ReleaseAsset]

    def find_installer_asset(self) -> ReleaseAsset | None:
        expected_name = f"vega-setup-{self.version.lower()}.exe"
        for asset in self.assets:
            if asset.name.lower() == expected_name:
                return asset
        for asset in self.assets:
            lower = asset.name.lower()
            if lower.startswith("vega-setup-") and lower.endswith(".exe"):
                return asset
        for asset in self.assets:
            lower = asset.name.lower()
            if lower.endswith(".exe") or lower.endswith(".msi"):
                return asset
        return None

    def find_manifest_asset(self) -> ReleaseAsset | None:
        for asset in self.assets:
            lower = asset.name.lower()
            if lower in {"manifest.json", "release-manifest.json", "vega-manifest.json"}:
                return asset
        return None


class GitHubServiceError(Exception):
    """Raised when GitHub Releases API cannot be queried or parsed."""


class GitHubService:
    """Queries the configured official GitHub repository for latest stable releases."""

    def __init__(self, owner: str, repo: str, timeout: float = 10.0) -> None:
        self.owner = owner.strip()
        self.repo = repo.strip()
        self.timeout = timeout

    @property
    def latest_release_url(self) -> str:
        return f"https://api.github.com/repos/{self.owner}/{self.repo}/releases/latest"

    def fetch_latest_stable_release(self) -> GitHubRelease:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "VEGA-Network-Monitor/1.1.0",
        }
        try:
            resp = requests.get(self.latest_release_url, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise GitHubServiceError(f"Network error contacting GitHub: {exc}") from exc

        if resp.status_code == 403 and "rate limit" in resp.text.lower():
            raise GitHubServiceError("GitHub API rate limit exceeded. Try again later.")
        if resp.status_code == 404:
            raise GitHubServiceError("No published stable release found.")
        if resp.status_code >= 400:
            raise GitHubServiceError(f"GitHub API returned HTTP {resp.status_code}.")

        try:
            data: dict[str, Any] = resp.json()
        except ValueError as exc:
            raise GitHubServiceError("Invalid JSON received from GitHub Releases API.") from exc

        if not isinstance(data, dict):
            raise GitHubServiceError("Unexpected response format from GitHub Releases API.")

        draft = bool(data.get("draft", False))
        prerelease = bool(data.get("prerelease", False))
        if draft or prerelease:
            raise GitHubServiceError("Latest release is a draft or prerelease and was ignored.")

        tag_name = str(data.get("tag_name") or "").strip()
        version_str = tag_name.lstrip("vV")
        if not version_str:
            raise GitHubServiceError("Release tag is missing a valid version.")

        raw_assets = data.get("assets") or []
        assets = [
            ReleaseAsset(
                name=str(a.get("name", "")),
                download_url=str(a.get("browser_download_url", "")),
                size=int(a.get("size") or 0),
                content_type=str(a.get("content_type", "")),
            )
            for a in raw_assets
            if isinstance(a, dict) and a.get("browser_download_url")
        ]

        return GitHubRelease(
            tag_name=tag_name,
            version=version_str,
            name=str(data.get("name") or tag_name),
            published_at=str(data.get("published_at") or ""),
            body=str(data.get("body") or ""),
            prerelease=prerelease,
            draft=draft,
            assets=assets,
        )
