"""Unit tests for Deadlock gameinfo.gi addon mount, VPK slot management, and CLI."""

from __future__ import annotations

from pathlib import Path

from deadlock_roulette.cli import main as cli_main
from deadlock_roulette.deadlock import (
    clean_installed_roulette,
    ensure_addons_enabled,
    is_addons_enabled,
    pick_roulette_vpk_path,
    save_manifest,
)
from deadlock_roulette.models import MergeReport

SAMPLE_GAMEINFO = """"GameInfo"
{
\tgame\t"citadel"
\tFileSystem
\t{
\t\tSearchPaths
\t\t{
\t\t\tGame\t\t\t\tcitadel
\t\t\tGame\t\t\t\tcore
\t\t}
\t}
\tConVars
\t{
\t\t"r_citadel_test" "1"
\t}
}
"""


def _make_fake_deadlock(tmp_path: Path) -> Path:
    root = tmp_path / "Deadlock"
    gi = root / "game" / "citadel" / "gameinfo.gi"
    gi.parent.mkdir(parents=True, exist_ok=True)
    gi.write_text(SAMPLE_GAMEINFO, encoding="utf-8")
    return root


def test_ensure_addons_enabled_mp_safe_and_idempotent(tmp_path: Path) -> None:
    root = _make_fake_deadlock(tmp_path)
    gi = root / "game" / "citadel" / "gameinfo.gi"

    assert not is_addons_enabled(root)
    changed = ensure_addons_enabled(root)
    assert changed is True
    assert is_addons_enabled(root)
    assert gi.with_name("gameinfo.gi.roulette_backup").is_file()

    # ConVars section must remain completely untouched
    text = gi.read_text(encoding="utf-8")
    assert '"r_citadel_test" "1"' in text

    # Second call is a no-op
    assert ensure_addons_enabled(root) is False


def test_pick_slot_avoids_existing_and_reuses_manifest(tmp_path: Path) -> None:
    root = _make_fake_deadlock(tmp_path)
    data_dir = tmp_path / "data"
    addons = root / "game" / "citadel" / "addons"
    addons.mkdir(parents=True, exist_ok=True)

    # User already has pak90_dir.vpk
    (addons / "pak90_dir.vpk").write_bytes(b"USER_MOD")

    slot1 = pick_roulette_vpk_path(root, data_dir=data_dir)
    assert slot1.name == "pak91_dir.vpk"

    # Simulate installing into pak91_dir.vpk
    slot1.write_bytes(b"ROULETTE_VPK")
    save_manifest(slot1, {}, MergeReport(output_vpk=str(slot1)), 10.0, 42, data_dir=data_dir)

    # Next roll should reuse pak91_dir.vpk rather than taking pak92_dir.vpk
    slot2 = pick_roulette_vpk_path(root, data_dir=data_dir)
    assert slot2 == slot1

    # Cleaning should remove ONLY pak91_dir.vpk, leaving user's pak90_dir.vpk intact
    removed = clean_installed_roulette(root, data_dir=data_dir)
    assert removed == [slot1]
    assert not slot1.exists()
    assert (addons / "pak90_dir.vpk").exists()


def test_cli_status_and_clean(tmp_path: Path, capsys) -> None:
    root = _make_fake_deadlock(tmp_path)
    rc = cli_main(["status", "--deadlock-dir", str(root), "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "deadlock_root" in out
    assert "max_size_mb" in out
