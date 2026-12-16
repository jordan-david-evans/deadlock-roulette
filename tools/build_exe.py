"""Build the Windows app as a folder: dist/DeadlockRoulette/DeadlockRoulette.exe

    uv sync --extra dev
    uv run python tools/build_exe.py

Uses --onedir --windowed --noupx with Windows version info so antivirus tools
flag it far less often than a single-file bundle.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deadlock_roulette import __version__

NAME = "DeadlockRoulette"
# Keep ssl, _ssl, _hashlib, socket, http, urllib, email (needed for HTTPS GameBanana API).
EXCLUDES = [
    "_lzma",
    "lzma",
    "_bz2",
    "bz2",
    "_decimal",
    "pyexpat",
    "_elementtree",
    "xml",
    "unittest",
    "pydoc",
]


def version_file(path: Path) -> Path:
    nums = [int(x) for x in __version__.split(".")] + [0] * 4
    v = tuple(nums[:4])
    path.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'jordan-david-evans'),
      StringStruct('FileDescription', 'Deadlock Roulette'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', '{NAME}'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('OriginalFilename', '{NAME}.exe'),
      StringStruct('ProductName', 'Deadlock Roulette'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
        encoding="utf-8",
    )
    return path


def main() -> int:
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    launcher = build / "launcher.py"
    launcher.write_text(
        "from deadlock_roulette.gui import main\nraise SystemExit(main())\n",
        encoding="utf-8",
    )
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--noupx",
        "--name",
        NAME,
        *[a for m in EXCLUDES for a in ("--exclude-module", m)],
        "--version-file",
        str(version_file(build / "version_info.txt")),
        "--paths",
        str(ROOT / "src"),
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(build / "pyinstaller"),
        "--specpath",
        str(build),
        str(launcher),
    ]
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
