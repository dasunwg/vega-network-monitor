from __future__ import annotations

import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests


@dataclass(slots=True)
class DownloadProgress:
    downloaded_bytes: int
    total_bytes: int
    percent: float
    speed_bps: float
    eta_seconds: float | None


class DownloadCancelled(Exception):
    """Raised when the user cancels an active download."""


class DownloadError(Exception):
    """Raised when downloading fails."""


class DownloadService:
    """Streams HTTPS installer downloads to disk with progress, ETA, and safe cancellation."""

    def __init__(self, chunk_size: int = 65536, timeout: float = 20.0) -> None:
        self.chunk_size = chunk_size
        self.timeout = timeout

    def download_file(
        self,
        url: str,
        destination: Path,
        cancel_event: threading.Event | None = None,
        on_progress: Callable[[DownloadProgress], None] | None = None,
    ) -> Path:
        if not url.lower().startswith("https://"):
            raise DownloadError("Refusing non-HTTPS download URL.")

        destination.parent.mkdir(parents=True, exist_ok=True)
        part_path = destination.with_suffix(destination.suffix + ".part")

        try:
            with requests.get(url, stream=True, timeout=self.timeout) as resp:
                resp.raise_for_status()
                raw_len = resp.headers.get("Content-Length")
                try:
                    total_bytes = max(0, int(raw_len)) if raw_len is not None else 0
                except (TypeError, ValueError):
                    total_bytes = 0

                if total_bytes > 0:
                    free_bytes = shutil.disk_usage(destination.parent).free
                    if free_bytes < total_bytes + (50 * 1024 * 1024):
                        raise DownloadError("Insufficient disk space for update download.")

                downloaded = 0
                start_time = time.monotonic()
                last_emit = start_time

                with part_path.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=self.chunk_size):
                        if cancel_event and cancel_event.is_set():
                            raise DownloadCancelled("Download cancelled by user.")
                        if not chunk:
                            continue
                        fh.write(chunk)
                        downloaded += len(chunk)

                        now = time.monotonic()
                        if on_progress and (now - last_emit >= 0.15 or (total_bytes and downloaded >= total_bytes)):
                            elapsed = max(now - start_time, 0.001)
                            speed = downloaded / elapsed
                            pct = (downloaded / total_bytes * 100.0) if total_bytes > 0 else 0.0
                            eta = ((total_bytes - downloaded) / speed) if (total_bytes > 0 and speed > 0) else None
                            on_progress(
                                DownloadProgress(
                                    downloaded_bytes=downloaded,
                                    total_bytes=total_bytes,
                                    percent=min(pct, 100.0),
                                    speed_bps=speed,
                                    eta_seconds=eta,
                                )
                            )
                            last_emit = now

                if downloaded == 0:
                    raise DownloadError("Downloaded file is empty.")
                if total_bytes > 0 and downloaded != total_bytes:
                    raise DownloadError(f"Incomplete download: received {downloaded} of {total_bytes} bytes.")

            part_path.replace(destination)
            return destination
        except DownloadCancelled:
            part_path.unlink(missing_ok=True)
            raise
        except DownloadError:
            part_path.unlink(missing_ok=True)
            raise
        except requests.RequestException as exc:
            part_path.unlink(missing_ok=True)
            raise DownloadError(f"Download failed: {exc}") from exc
        except OSError as exc:
            part_path.unlink(missing_ok=True)
            raise DownloadError(f"File system error during download: {exc}") from exc
