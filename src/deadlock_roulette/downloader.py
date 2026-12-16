"""Cached HTTP archive downloader with MD5 verification and size enforcement."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path

from deadlock_roulette.gamebanana import USER_AGENT
from deadlock_roulette.models import ModFile

CHUNK_SIZE = 65536


class DownloadError(RuntimeError):
    """Raised when downloading or verifying a mod file fails."""


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return cleaned or "mod_file"


def _file_md5(path: Path) -> str:
    hasher = hashlib.md5()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.hexdigest()


class SkinDownloader:
    """Downloads and caches GameBanana mod files on disk."""

    def __init__(self, cache_dir: Path, timeout: float = 60.0) -> None:
        self.files_dir = cache_dir / "files"
        self.timeout = timeout

    def cache_path_for(self, mod_file: ModFile) -> Path:
        safe = _sanitize_filename(mod_file.filename)
        return self.files_dir / f"{mod_file.file_id}_{safe}"

    def is_cached(self, mod_file: ModFile) -> bool:
        path = self.cache_path_for(mod_file)
        if not path.is_file():
            return False
        size = path.stat().st_size
        if mod_file.filesize > 0 and size != mod_file.filesize:
            return False
        return not (mod_file.md5 and _file_md5(path).lower() != mod_file.md5.lower())

    def download(
        self,
        mod_file: ModFile,
        max_size_bytes: int | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[Path, bool]:
        """Download mod_file into cache if needed. Returns (path, was_cache_hit)."""
        self.files_dir.mkdir(parents=True, exist_ok=True)
        target = self.cache_path_for(mod_file)
        if self.is_cached(mod_file):
            return target, True

        if max_size_bytes is not None and mod_file.filesize > max_size_bytes:
            raise DownloadError(
                f"{mod_file.filename} ({mod_file.size_mb:.2f} MB) exceeds limit "
                f"({max_size_bytes / (1024 * 1024):.2f} MB)"
            )

        req = urllib.request.Request(
            mod_file.download_url,
            headers={"User-Agent": USER_AGENT},
        )
        tmp_path = target.with_suffix(target.suffix + ".part")
        hasher = hashlib.md5()
        written = 0

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp, tmp_path.open("wb") as out:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise DownloadError("Download cancelled")
                    chunk = resp.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    written += len(chunk)
                    if max_size_bytes is not None and written > max_size_bytes:
                        raise DownloadError(
                            f"{mod_file.filename} exceeded size limit during download"
                        )
                    hasher.update(chunk)
                    out.write(chunk)

            if written == 0:
                raise DownloadError(f"{mod_file.filename}: empty download")

            if mod_file.md5 and hasher.hexdigest().lower() != mod_file.md5.lower():
                raise DownloadError(
                    f"{mod_file.filename}: MD5 mismatch "
                    f"(expected {mod_file.md5}, got {hasher.hexdigest()})"
                )

            os.replace(tmp_path, target)
            return target, False
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise DownloadError(f"Failed downloading {mod_file.filename}: {exc}") from exc
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
