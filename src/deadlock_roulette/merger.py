"""Download, extract, validate, and merge rolled hero skin VPKs into one roulette VPK."""

from __future__ import annotations

import random
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from deadlock_roulette.config import RouletteConfig
from deadlock_roulette.downloader import DownloadError, SkinDownloader
from deadlock_roulette.extractor import ExtractionError, extract_vpks_from_archive
from deadlock_roulette.models import MergeReport, RolledSkin
from deadlock_roulette.roller import SkinRoller
from deadlock_roulette.vpk import VpkError, pack_vpk_from_mapping, read_all_vpk_files

UNSAFE_BASENAMES = {
    "gameinfo.gi",
    "gameinfo_branchspecific.gi",
    "steam.inf",
}
UNSAFE_EXTENSIONS = {
    ".exe",
    ".dll",
    ".bat",
    ".cmd",
    ".ps1",
    ".vbs",
    ".msi",
    ".scr",
}

MergeProgressCallback = Callable[[int, int, str, str], None]


def is_safe_vpk_entry_path(entry_path: str) -> bool:
    """Return False for dangerous, non-asset, or path-traversal VPK entries."""
    norm = entry_path.replace("\\", "/").strip()
    if not norm or norm.startswith("/") or ":" in norm:
        return False
    parts = [p for p in norm.split("/") if p]
    if any(p in (".", "..") for p in parts):
        return False
    base = parts[-1].lower()
    if base in UNSAFE_BASENAMES:
        return False
    dot = base.rfind(".")
    return not (dot != -1 and base[dot:] in UNSAFE_EXTENSIONS)


def merge_rolled_skins(
    picks: dict[str, RolledSkin],
    output_vpk: Path,
    downloader: SkinDownloader,
    config: RouletteConfig,
    roller: SkinRoller | None = None,
    max_reroll_retries: int = 2,
    progress_callback: MergeProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> MergeReport:
    """Download, extract, and merge all rolled hero skins into a single VPK v2 archive."""
    report = MergeReport(output_vpk=str(output_vpk))
    merged_files: dict[str, bytes] = {}
    file_owners: dict[str, str] = {}
    max_bytes = config.max_size_bytes

    hero_names = sorted(picks.keys(), key=str.lower)
    total = len(hero_names)
    rng = random.Random()

    with tempfile.TemporaryDirectory(prefix="deadlock_roulette_") as tmp_root:
        tmp_root_path = Path(tmp_root)

        for idx, hero_name in enumerate(hero_names, start=1):
            if cancel_event is not None and cancel_event.is_set():
                report.failed_heroes[hero_name] = "cancelled"
                continue

            pick = picks[hero_name]
            tried_mod_ids: set[int] = set()
            hero_entries: dict[str, bytes] | None = None
            last_error = ""

            for attempt in range(max_reroll_retries + 1):
                tried_mod_ids.add(pick.mod.mod_id)
                if progress_callback is not None:
                    progress_callback(
                        idx - 1,
                        total,
                        hero_name,
                        f"Downloading {pick.mod.name} ({pick.file.size_mb:.1f} MB)...",
                    )
                try:
                    archive_path, _hit = downloader.download(
                        pick.file,
                        max_size_bytes=max_bytes,
                        cancel_event=cancel_event,
                    )
                    extract_dir = tmp_root_path / f"{idx}_{attempt}"
                    vpk_paths = extract_vpks_from_archive(archive_path, extract_dir, rng=rng)
                    entries: dict[str, bytes] = {}
                    for vpk_file in vpk_paths:
                        entries.update(read_all_vpk_files(vpk_file))
                    if not entries:
                        raise VpkError("VPK contained 0 entries")
                    hero_entries = entries
                    break
                except (DownloadError, ExtractionError, VpkError, OSError) as exc:
                    last_error = str(exc)
                    if (
                        roller is None
                        or pick.locked
                        or attempt >= max_reroll_retries
                        or (cancel_event is not None and cancel_event.is_set())
                    ):
                        break
                    replacement = roller.roll_hero(
                        hero=pick.hero,
                        config=config,
                        rng=rng,
                        extra_excluded_mod_ids=tried_mod_ids,
                        cancel_event=cancel_event,
                    )
                    if replacement is None:
                        break
                    pick = replacement
                    picks[hero_name] = replacement

            if hero_entries is None:
                pick.status = "failed"
                pick.error = last_error
                report.failed_heroes[hero_name] = last_error
                if progress_callback is not None:
                    progress_callback(idx, total, hero_name, f"Skipped ({last_error})")
                continue

            for entry_path, raw_bytes in hero_entries.items():
                if not is_safe_vpk_entry_path(entry_path):
                    report.skipped_unsafe_paths.append(f"{hero_name}: {entry_path}")
                    continue
                if entry_path in merged_files:
                    report.conflicts.append(
                        f"{entry_path} (kept {file_owners[entry_path]}, skipped {hero_name})"
                    )
                    continue
                merged_files[entry_path] = raw_bytes
                file_owners[entry_path] = hero_name

            pick.status = "merged"
            pick.error = ""
            report.included_heroes.append(hero_name)
            if progress_callback is not None:
                progress_callback(idx, total, hero_name, f"Merged {pick.mod.name}")

    if not merged_files:
        raise VpkError("No valid skin VPK entries were collected; aborting VPK build.")

    total_entries, unique_blobs = pack_vpk_from_mapping(merged_files, output_vpk)
    report.total_entries = total_entries
    report.unique_blobs = unique_blobs
    report.output_size_bytes = output_vpk.stat().st_size
    return report
