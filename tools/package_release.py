"""Build, self-test, and package a Deadlock Roulette release.

    uv sync --extra dev
    uv run python tools/package_release.py

Outputs in release/:
  DeadlockRoulette-v<ver>-windows.zip   app folder + README.txt + LICENSE.txt + THIRD_PARTY_NOTICES.txt
  deadlock-roulette-v<ver>-source.zip   git archive of HEAD
  SHA256SUMS.txt
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tkinter
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deadlock_roulette import __version__

NAME = "DeadlockRoulette"
REPO = "https://github.com/jordan-david-evans/deadlock-roulette"


def dist_license(dist_name: str) -> Path:
    dist = metadata.distribution(dist_name)
    for f in dist.files or []:
        if any(k in f.name.upper() for k in ("LICENSE", "COPYING")):
            return Path(dist.locate_file(f))
    raise FileNotFoundError(f"no licence file found for {dist_name}")


def third_party_notices() -> str:
    base = Path(sys.base_prefix)
    tcl_lib = Path(tkinter.Tcl().eval("info library"))
    tcl_ver = tkinter.Tcl().eval("info patchlevel")
    here = ROOT / "tools" / "licenses"
    parts = [
        (
            f"Python {sys.version.split()[0]} runtime (python313.dll, standard library, OpenSSL, MSVC runtime, Tcl)",
            base / "LICENSE.txt",
        ),
        (f"Tk {tcl_ver} (tk86t.dll)", tcl_lib.parent / "tk8.6" / "license.terms"),
        ("zlib 1.3.1 (zlib1.dll)", here / "zlib.txt"),
        ("libffi 3.4 (libffi-8.dll)", here / "libffi.txt"),
        (
            f"PyInstaller {metadata.version('pyinstaller')} bootloader (GPL with bootloader exception)",
            dist_license("pyinstaller"),
        ),
    ]
    out = [
        "Third-party software included in Deadlock Roulette",
        "=" * 50,
        "",
        "The Windows app bundles the components below. Their licence texts follow.",
        "",
    ]
    for title, path in parts:
        if not path.exists():
            raise FileNotFoundError(f"licence text missing for {title}: {path}")
        out += [
            "-" * 78,
            title,
            "-" * 78,
            "",
            path.read_text(encoding="utf-8", errors="replace").strip(),
            "",
        ]
    return "\n".join(out) + "\n"


def user_readme() -> str:
    return f"""Deadlock Roulette v{__version__}
{REPO}

Randomly fetch, cache, merge, and install Deadlock hero skin mods from GameBanana
before launching Deadlock.

HOW TO USE
1. Unzip this whole folder anywhere (keep DeadlockRoulette.exe next to its _internal folder).
2. Run DeadlockRoulette.exe.
   - Windows SmartScreen may warn you because the app is unsigned. Click "More info",
     then "Run anyway".
3. Adjust the Max Skin Size (MB) slider (default 10 MB; 0 = unlimited) and filters.
4. Click "Roll, Install & Launch Deadlock" (or "Roll All Skins" first to lock/reroll
   individual heroes before installing).

To remove the roulette skins: click "Remove Roulette VPK" in the app, or delete the
pakXX_dir.vpk it created in Deadlock/game/citadel/addons/.

WHAT IT CHANGES ON YOUR PC
- Downloads skin archives from GameBanana into %LOCALAPPDATA%\\deadlock-roulette\\cache.
- Merges selected hero skins into ONE pakXX_dir.vpk (default pak90_dir.vpk) inside
  Deadlock/game/citadel/addons/, leaving your other mods untouched.
- If addons are not enabled yet, adds the standard MP-safe SearchPaths addon mount
  to gameinfo.gi and saves a backup as gameinfo.gi.roulette_backup. Never edits ConVars.

SOURCE CODE
Open source under the MIT licence (LICENSE.txt): {REPO}
Bundled third-party software and licences: THIRD_PARTY_NOTICES.txt
"""


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    if subprocess.call([sys.executable, str(ROOT / "tools" / "build_exe.py")]) != 0:
        return 1
    app = ROOT / "dist" / NAME
    exe = app / f"{NAME}.exe"
    if not exe.exists():
        sys.exit("build did not produce the app folder")

    # Run packaged self-test so missing SSL/Tk/VPK modules fail here, not on a user's PC.
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "DEADLOCK_ROULETTE_GUI_SELFTEST": tmp, "LOCALAPPDATA": tmp}
        subprocess.run([str(exe)], env=env, timeout=60, check=False)
        report_file = Path(tmp) / "selftest.json"
        report = (
            json.loads(report_file.read_text(encoding="utf-8"))
            if report_file.exists()
            else {"ok": False}
        )
        print("self-test:", "; ".join(report.get("steps", [])))
        if not report.get("ok"):
            sys.exit("packaged app self-test FAILED:\n" + report.get("error", "no report written"))

    rel = ROOT / "release"
    shutil.rmtree(rel, ignore_errors=True)
    rel.mkdir()

    win_zip = rel / f"{NAME}-v{__version__}-windows.zip"
    top = f"{NAME}-v{__version__}"
    with zipfile.ZipFile(win_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(app.rglob("*")):
            if f.is_file():
                z.write(f, f"{top}/{f.relative_to(app).as_posix()}")
        z.writestr(f"{top}/README.txt", user_readme().replace("\n", "\r\n"))
        z.writestr(
            f"{top}/LICENSE.txt",
            (ROOT / "LICENSE").read_text(encoding="utf-8").replace("\n", "\r\n"),
        )
        z.writestr(
            f"{top}/THIRD_PARTY_NOTICES.txt",
            third_party_notices().replace("\r\n", "\n").replace("\n", "\r\n"),
        )

    src_zip = rel / f"deadlock-roulette-v{__version__}-source.zip"
    subprocess.check_call(
        [
            "git",
            "archive",
            "--format=zip",
            f"--prefix=deadlock-roulette-v{__version__}/",
            "-o",
            str(src_zip),
            "HEAD",
        ],
        cwd=ROOT,
    )
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if dirty:
        print("WARNING: uncommitted changes are not in the source zip:\n" + dirty)

    sums = "".join(f"{sha256(p)}  {p.name}\n" for p in (win_zip, src_zip))
    (rel / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    for p in (win_zip, src_zip):
        print(f"{p.name}  {p.stat().st_size / 1e6:.1f} MB")
    print(sums, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
