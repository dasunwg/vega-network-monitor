from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path

from packaging.version import InvalidVersion, Version
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from src.services.download_service import DownloadCancelled, DownloadError, DownloadProgress, DownloadService
from src.services.github_service import GitHubRelease, GitHubService, GitHubServiceError, UpdateChannel
from src.services.verification_service import VerificationService
from src.storage.database import DatabaseManager
from src.storage.settings_manager import SettingsManager, get_app_data_dir


class UpdateState(str, Enum):
    UP_TO_DATE = "up_to_date"
    CHECKING = "checking"
    UPDATE_AVAILABLE = "update_available"
    DOWNLOADING = "downloading"
    VERIFYING = "verifying"
    READY_TO_INSTALL = "ready_to_install"
    INSTALLING = "installing"
    FAILED = "failed"


@dataclass(slots=True)
class UpdateStatusSnapshot:
    state: UpdateState
    installed_version: str
    latest_version: str | None
    last_checked: str | None
    release: GitHubRelease | None
    installer_path: Path | None
    progress: DownloadProgress | None
    message: str
    channel: str = UpdateChannel.STABLE.value


def is_newer_version(installed: str, candidate: str) -> bool:
    """Strict semantic version comparison preventing accidental downgrades."""
    try:
        return Version(candidate.lstrip("vV")) > Version(installed.lstrip("vV"))
    except InvalidVersion:
        return False


class _TaskRunnable(QRunnable):
    def __init__(self, fn) -> None:
        super().__init__()
        self.fn = fn

    def run(self) -> None:
        self.fn()


class UpdateManager(QObject):
    """Independent GitHub Releases update manager decoupled from monitoring & UI."""

    status_changed = Signal(object)

    def __init__(
        self,
        installed_version: str,
        settings: SettingsManager,
        db: DatabaseManager,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.installed_version = installed_version
        self.settings = settings
        self.db = db
        self._pool = QThreadPool.globalInstance()
        self._cancel_event = threading.Event()
        self._updates_dir = get_app_data_dir() / "updates"
        self._updates_dir.mkdir(parents=True, exist_ok=True)

        self._logger = logging.getLogger("vega.updates")
        self._channel = UpdateChannel.normalize(settings.get("update_channel", UpdateChannel.STABLE.value))
        self._current_release: GitHubRelease | None = None
        self._verified_installer: Path | None = None
        self._state = UpdateState.UP_TO_DATE
        self._latest_version: str | None = installed_version
        self._last_checked: str | None = settings.get("last_update_check")

        self.github = GitHubService(
            owner=str(settings.get("github_owner", "dasunwg")),
            repo=str(settings.get("github_repo", "vega-network-monitor")),
        )
        self.downloader = DownloadService()
        self.verifier = VerificationService()

    @property
    def channel(self) -> UpdateChannel:
        return self._channel

    def set_channel(self, channel: str | UpdateChannel, trigger_check: bool = True) -> None:
        normalized = UpdateChannel.normalize(channel)
        if normalized == self._channel:
            return
        self._channel = normalized
        self.settings.set("update_channel", normalized.value)
        self._current_release = None
        self._verified_installer = None
        if self._state in (UpdateState.UPDATE_AVAILABLE, UpdateState.READY_TO_INSTALL, UpdateState.FAILED):
            self._state = UpdateState.UP_TO_DATE
            self._latest_version = self.installed_version
        self.status_changed.emit(self.current_snapshot("Update channel changed."))
        if trigger_check:
            self.check_for_updates()

    def current_snapshot(self, message: str = "Up to date", progress: DownloadProgress | None = None) -> UpdateStatusSnapshot:
        return UpdateStatusSnapshot(
            state=self._state,
            installed_version=self.installed_version,
            latest_version=self._latest_version,
            last_checked=self._last_checked,
            release=self._current_release,
            installer_path=self._verified_installer,
            progress=progress,
            message=message,
            channel=self._channel.value,
        )

    def check_for_updates(self) -> None:
        if self._state in (UpdateState.CHECKING, UpdateState.DOWNLOADING, UpdateState.VERIFYING, UpdateState.INSTALLING):
            return
        self._state = UpdateState.CHECKING
        self.status_changed.emit(self.current_snapshot("Checking GitHub Releases..."))
        self._pool.start(_TaskRunnable(self._run_check))

    def _run_check(self) -> None:
        channel = self._channel
        try:
            release = self.github.fetch_latest_release(channel)
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
            self._last_checked = now_str
            self.settings.set("last_update_check", now_str)
            self._current_release = release
            self._latest_version = release.version

            if is_newer_version(self.installed_version, release.version):
                self._state = UpdateState.UPDATE_AVAILABLE
                label = "Developer beta" if release.prerelease else "Update"
                msg = f"{label} v{release.version} is available."
                self.db.log_update_event(self.installed_version, release.version, "update_available", msg)
                self.status_changed.emit(self.current_snapshot(msg))
            else:
                self._state = UpdateState.UP_TO_DATE
                msg = f"VEGA v{self.installed_version} is up to date."
                self.db.log_update_event(self.installed_version, release.version, "up_to_date", msg)
                self.status_changed.emit(self.current_snapshot(msg))
        except GitHubServiceError as exc:
            self._state = UpdateState.FAILED
            msg = str(exc)
            self._logger.warning("Update check failed: %s", msg)
            self.db.log_update_event(self.installed_version, None, "check_failed", msg)
            self.status_changed.emit(self.current_snapshot(msg))
        except Exception as exc:
            self._state = UpdateState.FAILED
            msg = f"Unexpected error checking for updates: {exc}"
            self._logger.exception("Unexpected error during update check")
            self.db.log_update_event(self.installed_version, None, "check_failed", msg)
            self.status_changed.emit(self.current_snapshot(msg))

    def start_download(self) -> None:
        if self._state in (UpdateState.DOWNLOADING, UpdateState.VERIFYING, UpdateState.INSTALLING):
            return
        if not self._current_release:
            return
        installer_asset = self._current_release.find_installer_asset()
        manifest_asset = self._current_release.find_manifest_asset()
        if not installer_asset or not manifest_asset:
            self._state = UpdateState.FAILED
            self.status_changed.emit(self.current_snapshot("Release is missing installer or signed manifest."))
            return

        self._cancel_event.clear()
        self._verified_installer = None
        self._state = UpdateState.DOWNLOADING
        self.status_changed.emit(self.current_snapshot("Starting download..."))
        self._pool.start(_TaskRunnable(lambda: self._run_download_and_verify(installer_asset, manifest_asset)))

    def cancel_download(self) -> None:
        self._cancel_event.set()

    def _run_download_and_verify(self, installer_asset, manifest_asset) -> None:
        assert self._current_release is not None
        installer_dest = self._updates_dir / installer_asset.name
        manifest_dest = self._updates_dir / manifest_asset.name

        try:
            self.downloader.download_file(manifest_asset.download_url, manifest_dest, self._cancel_event)
            self.downloader.download_file(
                installer_asset.download_url,
                installer_dest,
                self._cancel_event,
                on_progress=lambda p: self.status_changed.emit(self.current_snapshot("Downloading update...", progress=p)),
            )

            self._state = UpdateState.VERIFYING
            self.status_changed.emit(self.current_snapshot("Verifying SHA-256 and release signature..."))

            result = self.verifier.verify_installer(
                installer_dest,
                manifest_dest,
                expected_version=self._current_release.version,
            )
            if not result.valid:
                installer_dest.unlink(missing_ok=True)
                manifest_dest.unlink(missing_ok=True)
                self._state = UpdateState.FAILED
                self.db.log_update_event(self.installed_version, self._current_release.version, "verification_failed", result.message)
                self.status_changed.emit(self.current_snapshot(result.message))
                return

            self._verified_installer = installer_dest
            self._state = UpdateState.READY_TO_INSTALL
            self.db.log_update_event(self.installed_version, self._current_release.version, "ready_to_install", result.message)
            self.status_changed.emit(self.current_snapshot("Verified and ready to install."))
        except DownloadCancelled:
            installer_dest.unlink(missing_ok=True)
            manifest_dest.unlink(missing_ok=True)
            self._state = UpdateState.UPDATE_AVAILABLE
            self.status_changed.emit(self.current_snapshot("Download cancelled."))
        except DownloadError as exc:
            installer_dest.unlink(missing_ok=True)
            manifest_dest.unlink(missing_ok=True)
            self._state = UpdateState.FAILED
            self.db.log_update_event(self.installed_version, self._current_release.version, "download_failed", str(exc))
            self.status_changed.emit(self.current_snapshot(str(exc)))
        except Exception as exc:
            installer_dest.unlink(missing_ok=True)
            manifest_dest.unlink(missing_ok=True)
            self._state = UpdateState.FAILED
            msg = f"Unexpected error during update: {exc}"
            self._logger.exception("Unexpected error during update download/verification")
            self.db.log_update_event(self.installed_version, self._current_release.version, "update_failed", msg)
            self.status_changed.emit(self.current_snapshot(msg))
