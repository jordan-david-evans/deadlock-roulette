"""Tests for core data models and config persistence."""

from __future__ import annotations

from pathlib import Path

from deadlock_roulette.config import RouletteConfig, load_config, save_config
from deadlock_roulette.models import HeroCategory, ModCandidate, ModFile, RolledSkin, RollResult


def test_mod_file_properties() -> None:
    mf = ModFile(
        file_id=123,
        filename="cool_skin.tar.gz",
        filesize=5 * 1024 * 1024,
        download_url="https://gamebanana.com/dl/123",
    )
    assert mf.size_mb == 5.0
    assert mf.extension == ".tar.gz"

    mf2 = ModFile(
        file_id=124,
        filename="SKIN.VPK",
        filesize=1024,
        download_url="https://gamebanana.com/dl/124",
    )
    assert mf2.extension == ".vpk"


def test_rolled_skin_roundtrip() -> None:
    hero = HeroCategory(category_id=33306, name="Abrams", item_count=146)
    mod = ModCandidate(
        mod_id=757749,
        name="Test Skin",
        hero_name="Abrams",
        hero_category_id=33306,
        profile_url="https://gamebanana.com/mods/757749",
        author="Tester",
        likes=12,
    )
    mf = ModFile(
        file_id=1937603,
        filename="test.zip",
        filesize=2_000_000,
        download_url="https://gamebanana.com/dl/1937603",
        md5="abc123",
    )
    pick = RolledSkin(hero=hero, mod=mod, file=mf, locked=True)
    restored = RolledSkin.from_dict(pick.to_dict())
    assert restored == pick

    result = RollResult(picks={"Abrams": pick}, seed=42)
    assert result.total_bytes == 2_000_000
    assert round(result.total_mb, 2) == round(2_000_000 / (1024 * 1024), 2)


def test_config_save_and_load(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg = RouletteConfig(
        max_size_mb=7.5,
        allow_nsfw=True,
        min_likes=5,
        excluded_heroes=["Abrams"],
        excluded_mod_ids=[111, 222],
    )
    assert cfg.max_size_bytes == int(7.5 * 1024 * 1024)
    save_config(cfg, cfg_path)

    loaded = load_config(cfg_path)
    assert loaded.max_size_mb == 7.5
    assert loaded.allow_nsfw is True
    assert loaded.min_likes == 5
    assert loaded.excluded_heroes == ["Abrams"]
    assert loaded.excluded_mod_ids == [111, 222]


def test_config_unlimited_size() -> None:
    cfg = RouletteConfig(max_size_mb=0)
    assert cfg.max_size_bytes is None
