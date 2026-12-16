"""Multi-format archive extraction (.vpk, .zip, .rar, .7z, .tar.*) and VPK discovery."""

from __future__ import annotations

import random
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

CHUNK_VPK_RE = re.compile(r"_\d{3}\.vpk$", re.IGNORECASE)


class ExtractionError(RuntimeError):
    """Raised when an archive cannot be extracted or contains no VPK files."""


def _is_within_directory(base_dir: Path, target_path: Path) -> bool:
    try:
        target_path.resolve().relative_to(base_dir.resolve())
        return True
    except ValueError:
        return False


def _extract_zip(archive_path: Path, dest_dir: Path) -> None:
    try:
        with zipfile.ZipFile(archive_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                target = dest_dir / member.filename
                if not _is_within_directory(dest_dir, target):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise ExtractionError(f"ZIP extraction failed for {archive_path.name}: {exc}") from exc


def _run_external_extractor(cmd: list[str], archive_path: Path) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode == 0:
            return True, ""
        err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        return False, err
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{archive_path.name}: {exc}"


def _extract_with_system_tools(archive_path: Path, dest_dir: Path) -> None:
    errors: list[str] = []

    tar_bin = shutil.which("tar")
    if tar_bin:
        ok, err = _run_external_extractor(
            [tar_bin, "-xf", str(archive_path), "-C", str(dest_dir)],
            archive_path,
        )
        if ok:
            return
        errors.append(f"tar: {err}")

    sevenz_bin = shutil.which("7z") or shutil.which("7za") or shutil.which("7zz")
    if sevenz_bin:
        ok, err = _run_external_extractor(
            [sevenz_bin, "x", "-y", f"-o{dest_dir}", str(archive_path)],
            archive_path,
        )
        if ok:
            return
        errors.append(f"7z: {err}")

    unrar_bin = shutil.which("unrar")
    if unrar_bin and archive_path.suffix.lower() == ".rar":
        ok, err = _run_external_extractor(
            [unrar_bin, "x", "-y", str(archive_path), str(dest_dir)],
            archive_path,
        )
        if ok:
            return
        errors.append(f"unrar: {err}")

    detail = "; ".join(errors) if errors else "no archive extractor (tar/7z/unrar) found on PATH"
    raise ExtractionError(f"Could not extract {archive_path.name}: {detail}")


def _is_chunk_only_vpk(path: Path) -> bool:
    """Return True if path looks like a raw VPK data chunk (e.g. pak01_000.vpk) with a sibling _dir.vpk."""
    if not CHUNK_VPK_RE.search(path.name):
        return False
    prefix = path.name[:-8]  # strip _NNN.vpk
    dir_sibling = path.with_name(f"{prefix}_dir.vpk")
    return dir_sibling.is_file()


def discover_vpks(root_dir: Path, rng: random.Random | None = None) -> list[Path]:
    """Find usable .vpk files inside an extracted archive directory.

    If the archive contains multiple variant subfolders (each holding its own VPKs),
    picks one variant folder so alternate skin styles don't overwrite each other.
    """
    all_vpks = [
        p
        for p in sorted(root_dir.rglob("*"))
        if p.is_file() and p.suffix.lower() == ".vpk" and not _is_chunk_only_vpk(p)
    ]
    if not all_vpks:
        return []

    by_parent: dict[Path, list[Path]] = {}
    for vpk in all_vpks:
        by_parent.setdefault(vpk.parent, []).append(vpk)

    if len(by_parent) == 1:
        return all_vpks

    # Prefer a shallowest/root directory if it directly has VPKs; otherwise pick one variant subfolder.
    parents = sorted(by_parent.keys(), key=lambda p: (len(p.parts), str(p).lower()))
    min_depth = len(parents[0].parts)
    shallowest = [p for p in parents if len(p.parts) == min_depth]
    if len(shallowest) == 1:
        return by_parent[shallowest[0]]
    chosen = rng.choice(shallowest) if rng is not None else shallowest[0]
    return by_parent[chosen]


def extract_vpks_from_archive(
    archive_path: Path,
    work_dir: Path,
    rng: random.Random | None = None,
) -> list[Path]:
    """Extract an archive (or return a direct .vpk) and return discovered VPK paths."""
    lower = archive_path.name.lower()
    if lower.endswith(".vpk"):
        return [archive_path]

    work_dir.mkdir(parents=True, exist_ok=True)
    if lower.endswith(".zip"):
        _extract_zip(archive_path, work_dir)
    else:
        _extract_with_system_tools(archive_path, work_dir)

    vpks = discover_vpks(work_dir, rng=rng)
    if not vpks:
        raise ExtractionError(f"No .vpk files found inside {archive_path.name}")
    return vpks
