"""Deadlock path detection, MP-safe gameinfo.gi addon mount, VPK slot management, and Steam launcher."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from deadlock_roulette.config import (
    DEFAULT_ROULETTE_PAK_SLOT,
    STEAM_APP_ID_DEADLOCK,
    default_data_dir,
)
from deadlock_roulette.models import MergeReport, RolledSkin

VDF_PATH_RE = re.compile(r'"path"\s+"([^"]+)"', re.IGNORECASE)
ADDONS_MOUNT_RE = re.compile(r"^\s*Game\s+citadel/addons\s*$", re.IGNORECASE | re.MULTILINE)
SEARCHPATHS_OPEN_RE = re.compile(r"(SearchPaths\s*\{)", re.IGNORECASE)


class DeadlockNotFoundError(RuntimeError):
    """Raised when Deadlock installation directory cannot be located."""


def _candidate_steam_roots() -> list[Path]:
    roots: list[Path] = []
    if os.name == "nt":
        try:
            import winreg  # type: ignore[import-not-found]

            for hive, subkey, val in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, subkey) as key:
                        raw, _ = winreg.QueryValueEx(key, val)
                        if raw:
                            roots.append(Path(str(raw)))
                except OSError:
                    continue
        except ImportError:
            pass
        roots.extend(
            [
                Path(r"C:\Program Files (x86)\Steam"),
                Path(r"C:\Program Files\Steam"),
                Path(r"D:\Steam"),
                Path(r"D:\SteamLibrary"),
            ]
        )
    else:
        home = Path.home()
        roots.extend(
            [
                home / ".local/share/Steam",
                home / ".steam/steam",
                home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
            ]
        )
    seen: set[str] = set()
    unique: list[Path] = []
    for r in roots:
        key = str(r).lower()
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def _library_folders_from_steam(steam_root: Path) -> list[Path]:
    libs = [steam_root]
    vdf = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf.is_file():
        try:
            text = vdf.read_text(encoding="utf-8", errors="ignore")
            for match in VDF_PATH_RE.finditer(text):
                raw = match.group(1).replace("\\\\", "\\")
                libs.append(Path(raw))
        except OSError:
            pass
    return libs


def is_valid_deadlock_root(path: Path) -> bool:
    return (path / "game" / "citadel" / "gameinfo.gi").is_file()


def find_deadlock_root(override_dir: str | Path | None = None) -> Path:
    """Locate the Deadlock installation root containing game/citadel/gameinfo.gi."""
    candidates: list[Path] = []
    if override_dir:
        candidates.append(Path(override_dir))
    env_dir = os.environ.get("DEADLOCK_DIR")
    if env_dir:
        candidates.append(Path(env_dir))

    for steam_root in _candidate_steam_roots():
        for lib in _library_folders_from_steam(steam_root):
            candidates.append(lib / "steamapps" / "common" / "Deadlock")

    for cand in candidates:
        if is_valid_deadlock_root(cand):
            return cand.resolve()

    raise DeadlockNotFoundError(
        "Could not locate Deadlock installation. Set --deadlock-dir or DEADLOCK_DIR "
        "to the folder containing game/citadel/gameinfo.gi."
    )


def gameinfo_path(deadlock_root: Path) -> Path:
    return deadlock_root / "game" / "citadel" / "gameinfo.gi"


def addons_dir(deadlock_root: Path) -> Path:
    return deadlock_root / "game" / "citadel" / "addons"


def is_addons_enabled(deadlock_root: Path) -> bool:
    gi = gameinfo_path(deadlock_root)
    if not gi.is_file():
        return False
    text = gi.read_text(encoding="utf-8", errors="replace")
    return bool(ADDONS_MOUNT_RE.search(text))


def ensure_addons_enabled(deadlock_root: Path) -> bool:
    """Enable standard MP-safe citadel/addons SearchPaths mount without touching ConVars.

    Returns True if gameinfo.gi was modified, False if addons were already enabled.
    """
    gi = gameinfo_path(deadlock_root)
    if not gi.is_file():
        raise DeadlockNotFoundError(f"Missing gameinfo.gi at {gi}")

    text = gi.read_text(encoding="utf-8", errors="replace")
    if ADDONS_MOUNT_RE.search(text):
        return False

    # Back up stock gameinfo.gi once before modifying
    backup = gi.with_name("gameinfo.gi.roulette_backup")
    mcp_backup = gi.with_name("gameinfo.gi.mcp_backup")
    if not backup.is_file() and not mcp_backup.is_file():
        shutil.copy2(gi, backup)

    match = SEARCHPATHS_OPEN_RE.search(text)
    if not match:
        raise RuntimeError(f"Could not find SearchPaths block in {gi}")

    # Insert standard MP-safe addon mount right inside SearchPaths { ... }
    insertion = (
        "\n"
        "\t\t\tGame\t\t\t\tcitadel/addons\n"
        "\t\t\tMod\t\t\t\t\tcitadel\n"
        "\t\t\tWrite\t\t\t\tcitadel\n"
    )
    # Remove commented-out citadel/addons line if present, otherwise insert right after SearchPaths {
    patched = text[: match.end()] + insertion + text[match.end() :]
    tmp = gi.with_suffix(".gi.tmp")
    tmp.write_text(patched, encoding="utf-8")
    os.replace(tmp, gi)
    return True


def manifest_path(data_dir: Path | None = None) -> Path:
    return (data_dir or default_data_dir()) / "active_roll.json"


def load_manifest(data_dir: Path | None = None) -> dict[str, Any] | None:
    path = manifest_path(data_dir)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except (OSError, ValueError):
        return None


def save_manifest(
    vpk_path: Path,
    picks: dict[str, RolledSkin],
    report: MergeReport,
    max_size_mb: float,
    seed: int | None,
    data_dir: Path | None = None,
) -> Path:
    path = manifest_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "vpk_path": str(vpk_path),
        "max_size_mb": max_size_mb,
        "seed": seed,
        "included_heroes": report.included_heroes,
        "failed_heroes": report.failed_heroes,
        "total_entries": report.total_entries,
        "unique_blobs": report.unique_blobs,
        "output_size_bytes": report.output_size_bytes,
        "conflicts_count": len(report.conflicts),
        "picks": {hero: pick.to_dict() for hero, pick in picks.items()},
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def pick_roulette_vpk_path(
    deadlock_root: Path,
    preferred_slot: int | None = None,
    data_dir: Path | None = None,
) -> Path:
    """Choose a safe pakXX_dir.vpk slot inside citadel/addons without clobbering user mods."""
    target_dir = addons_dir(deadlock_root)
    target_dir.mkdir(parents=True, exist_ok=True)

    # Reuse our own previously managed slot if it still points inside addons_dir
    existing = load_manifest(data_dir)
    if existing and preferred_slot is None:
        prev_raw = existing.get("vpk_path")
        if prev_raw:
            prev_path = Path(str(prev_raw))
            if prev_path.parent.resolve() == target_dir.resolve():
                return prev_path

    if preferred_slot is not None:
        if not 1 <= preferred_slot <= 99:
            raise ValueError("pak_slot must be between 1 and 99")
        return target_dir / f"pak{preferred_slot:02d}_dir.vpk"

    # Prefer high slots (90..99, then 89..01) so roulette doesn't collide with pak01..pak10
    order = list(range(DEFAULT_ROULETTE_PAK_SLOT, 100)) + list(
        range(DEFAULT_ROULETTE_PAK_SLOT - 1, 0, -1)
    )
    for slot in order:
        cand = target_dir / f"pak{slot:02d}_dir.vpk"
        if not cand.exists():
            return cand

    raise RuntimeError("All 99 pakXX_dir.vpk slots in citadel/addons are occupied.")


def clean_installed_roulette(
    deadlock_root: Path | None = None,
    data_dir: Path | None = None,
) -> list[Path]:
    """Remove the active roulette VPK (only the file tracked by our manifest) and clear manifest."""
    removed: list[Path] = []
    mpath = manifest_path(data_dir)
    manifest = load_manifest(data_dir)
    if manifest and manifest.get("vpk_path"):
        vpk = Path(str(manifest["vpk_path"]))
        if vpk.is_file():
            vpk.unlink()
            removed.append(vpk)
    if mpath.is_file():
        mpath.unlink()
    return removed


def _find_steam_exe() -> Path | None:
    if os.name == "nt":
        for root in _candidate_steam_roots():
            exe = root / "steam.exe"
            if exe.is_file():
                return exe
        found = shutil.which("steam")
        return Path(found) if found else None
    found = shutil.which("steam")
    return Path(found) if found else None


def launch_deadlock(
    deadlock_root: Path | None = None,
    extra_args: list[str] | None = None,
) -> str:
    """Launch Deadlock via Steam (preferred) or steam:// URI."""
    args = [a for a in (extra_args or []) if a.strip()]
    steam_exe = _find_steam_exe()

    if steam_exe is not None:
        cmd = [str(steam_exe), "-applaunch", str(STEAM_APP_ID_DEADLOCK), *args]
        subprocess.Popen(cmd)
        return " ".join(cmd)

    uri = f"steam://rungameid/{STEAM_APP_ID_DEADLOCK}"
    if os.name == "nt":
        os.startfile(uri)  # type: ignore[attr-defined]
        return uri
    opener = shutil.which("xdg-open") or shutil.which("open")
    if opener:
        subprocess.Popen([opener, uri])
        return f"{opener} {uri}"

    if deadlock_root is not None:
        exe = deadlock_root / "game" / "bin" / "win64" / "deadlock.exe"
        if exe.is_file():
            subprocess.Popen([str(exe), *args])
            return str(exe)

    raise RuntimeError("Could not find Steam or Deadlock executable to launch.")
