from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

import requests
from packaging.version import InvalidVersion, Version


class UpdateChannel(str, Enum):
    STABLE = "stable"
    DEVELOPER = "developer"

    @classmethod
    def normalize(cls, value: str | UpdateChannel | None) -> "UpdateChannel":
        if isinstance(value, cls):
            return value
        if str(value or "").strip().lower() == cls.DEVELOPER.value:
            return cls.DEVELOPER
        return cls.STABLE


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
    """Queries the configured official GitHub repository for Stable or Developer releases."""

    def __init__(self, owner: str, repo: str, timeout: float = 10.0) -> None:
        self.owner = owner.strip()
        self.repo = repo.strip()
        self.timeout = timeout

    @property
    def latest_release_url(self) -> str:
        return f"https://api.github.com/repos/{self.owner}/{self.repo}/releases/latest"

    @property
    def releases_url(self) -> str:
        return f"https://api.github.com/repos/{self.owner}/{self.repo}/releases?per_page=20"

    def _request_json(self, url: str) -> Any:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "VEGA-Network-Monitor/2.0.0-beta.1",
        }
        try:
            resp = requests.get(url, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise GitHubServiceError(f"Network error contacting GitHub: {exc}") from exc

        if resp.status_code == 403 and "rate limit" in resp.text.lower():
            raise GitHubServiceError("GitHub API rate limit exceeded. Try again later.")
        if resp.status_code == 404:
            raise GitHubServiceError("No published release found.")
        if resp.status_code >= 400:
            raise GitHubServiceError(f"GitHub API returned HTTP {resp.status_code}.")

        try:
            return resp.json()
        except ValueError as exc:
            raise GitHubServiceError("Invalid JSON received from GitHub Releases API.") from exc

    @staticmethod
    def _parse_release(data: dict[str, Any]) -> GitHubRelease | None:
        if not isinstance(data, dict):
            return None
        tag_name = str(data.get("tag_name") or "").strip()
        version_str = tag_name.lstrip("vV")
        if not version_str:
            return None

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
            prerelease=bool(data.get("prerelease", False)),
            draft=bool(data.get("draft", False)),
            assets=assets,
        )

    def fetch_latest_stable_release(self) -> GitHubRelease:
        data = self._request_json(self.latest_release_url)
        if not isinstance(data, dict):
            raise GitHubServiceError("Unexpected response format from GitHub Releases API.")

        release = self._parse_release(data)
        if release is None:
            raise GitHubServiceError("Release tag is missing a valid version.")
        if release.draft or release.prerelease:
            raise GitHubServiceError("Latest release is a draft or prerelease and was ignored.")
        try:
            if Version(release.version).is_prerelease:
                raise GitHubServiceError("Latest release has a prerelease version and was ignored.")
        except InvalidVersion as exc:
            raise GitHubServiceError("Release tag is missing a valid semantic version.") from exc
        return release

    def fetch_latest_release(self, channel: UpdateChannel | str = UpdateChannel.STABLE) -> GitHubRelease:
        target_channel = UpdateChannel.normalize(channel)
        data = self._request_json(self.releases_url)
        if not isinstance(data, list):
            raise GitHubServiceError("Unexpected response format from GitHub Releases API.")

        candidates: list[tuple[Version, GitHubRelease]] = []
        for item in data:
            release = self._parse_release(item)
            if release is None or release.draft:
                continue
            try:
                parsed_ver = Version(release.version)
            except InvalidVersion:
                continue

            if target_channel == UpdateChannel.STABLE:
                if release.prerelease or parsed_ver.is_prerelease:
                    continue

            candidates.append((parsed_ver, release))

        if not candidates:
            if target_channel == UpdateChannel.STABLE:
                raise GitHubServiceError("No published stable release found.")
            raise GitHubServiceError("No published stable or developer release found.")

        candidates.sort(key=lambda pair: pair[0], reverse=True)
        return candidates[0][1]
