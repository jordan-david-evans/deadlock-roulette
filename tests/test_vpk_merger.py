"""Unit tests for VPK reader/packer, archive extractor, downloader cache, and merger."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

from deadlock_roulette.config import RouletteConfig
from deadlock_roulette.downloader import SkinDownloader
from deadlock_roulette.extractor import discover_vpks, extract_vpks_from_archive
from deadlock_roulette.merger import is_safe_vpk_entry_path, merge_rolled_skins
from deadlock_roulette.models import HeroCategory, ModCandidate, ModFile, RolledSkin
from deadlock_roulette.vpk import pack_vpk_from_mapping, read_all_vpk_files


def test_vpk_pack_dedup_and_read_roundtrip(tmp_path: Path) -> None:
    vpk_path = tmp_path / "pak90_dir.vpk"
    shared = b"SHARED_TEXTURE_BLOB_" * 200
    mapping = {
        "materials/heroes/abrams/a.vtex_c": shared,
        "materials/heroes/abrams/b.vtex_c": shared,
        "models/heroes_staging/abrams/abrams.vmdl_c": b"MODEL_DATA_12345",
        "root_file.txt": b"hello",
    }
    total_entries, unique_blobs = pack_vpk_from_mapping(mapping, vpk_path)
    assert total_entries == 4
    assert unique_blobs == 3
    assert vpk_path.is_file()

    restored = read_all_vpk_files(vpk_path)
    assert restored == mapping


def test_extract_vpks_from_zip_and_variants(tmp_path: Path) -> None:
    # Build two sample VPKs in variant folders inside a zip
    vpk_a = tmp_path / "a.vpk"
    vpk_b = tmp_path / "b.vpk"
    pack_vpk_from_mapping({"models/a.vmdl_c": b"AAA"}, vpk_a)
    pack_vpk_from_mapping({"models/b.vmdl_c": b"BBB"}, vpk_b)

    zip_path = tmp_path / "variants.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(vpk_a, "VariantA/pak01_dir.vpk")
        zf.write(vpk_b, "VariantB/pak01_dir.vpk")

    out_dir = tmp_path / "extracted"
    found = extract_vpks_from_archive(zip_path, out_dir)
    # Only one variant subfolder should be selected
    assert len(found) == 1
    assert found[0].name == "pak01_dir.vpk"


def test_discover_vpks_ignores_chunk_files(tmp_path: Path) -> None:
    (tmp_path / "pak01_dir.vpk").write_bytes(b"dir")
    (tmp_path / "pak01_000.vpk").write_bytes(b"chunk0")
    (tmp_path / "pak01_001.vpk").write_bytes(b"chunk1")
    found = discover_vpks(tmp_path)
    assert [p.name for p in found] == ["pak01_dir.vpk"]


def test_safety_filter() -> None:
    assert is_safe_vpk_entry_path("models/heroes_staging/abrams/abrams.vmdl_c")
    assert not is_safe_vpk_entry_path("gameinfo.gi")
    assert not is_safe_vpk_entry_path("citadel/gameinfo.gi")
    assert not is_safe_vpk_entry_path("../escape.vmdl_c")
    assert not is_safe_vpk_entry_path("bin/evil.dll")


def test_merge_rolled_skins_from_cached_archives(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    downloader = SkinDownloader(cache_dir)

    # Create two cached archives: one direct .vpk, one .zip containing a .vpk
    vpk1_bytes_path = tmp_path / "abrams.vpk"
    pack_vpk_from_mapping(
        {
            "models/heroes_staging/abrams/abrams.vmdl_c": b"ABRAMS_SKIN",
            "materials/shared.vmat_c": b"FROM_ABRAMS",
            "gameinfo.gi": b"UNSAFE_SHOULD_SKIP",
        },
        vpk1_bytes_path,
    )
    vpk1_raw = vpk1_bytes_path.read_bytes()
    mf1 = ModFile(
        file_id=1001,
        filename="abrams.vpk",
        filesize=len(vpk1_raw),
        download_url="https://example.invalid/1001",
        md5=hashlib.md5(vpk1_raw).hexdigest(),
    )
    downloader.files_dir.mkdir(parents=True, exist_ok=True)
    downloader.cache_path_for(mf1).write_bytes(vpk1_raw)

    vpk2_path = tmp_path / "haze.vpk"
    pack_vpk_from_mapping(
        {
            "models/heroes_staging/haze/haze.vmdl_c": b"HAZE_SKIN",
            "materials/shared.vmat_c": b"FROM_HAZE_CONFLICT",
        },
        vpk2_path,
    )
    zip2_path = tmp_path / "haze.zip"
    with zipfile.ZipFile(zip2_path, "w") as zf:
        zf.write(vpk2_path, "pak01_dir.vpk")
    zip2_raw = zip2_path.read_bytes()
    mf2 = ModFile(
        file_id=1002,
        filename="haze.zip",
        filesize=len(zip2_raw),
        download_url="https://example.invalid/1002",
        md5=hashlib.md5(zip2_raw).hexdigest(),
    )
    downloader.cache_path_for(mf2).write_bytes(zip2_raw)

    picks = {
        "Abrams": RolledSkin(
            hero=HeroCategory(33306, "Abrams", 10),
            mod=ModCandidate(1, "Cool Abrams", "Abrams", 33306, "https://gb/1"),
            file=mf1,
        ),
        "Haze": RolledSkin(
            hero=HeroCategory(33311, "Haze", 10),
            mod=ModCandidate(2, "Cool Haze", "Haze", 33311, "https://gb/2"),
            file=mf2,
        ),
    }

    out_vpk = tmp_path / "pak90_dir.vpk"
    report = merge_rolled_skins(
        picks=picks,
        output_vpk=out_vpk,
        downloader=downloader,
        config=RouletteConfig(max_size_mb=10.0),
    )

    assert report.included_heroes == ["Abrams", "Haze"]
    assert report.failed_heroes == {}
    assert len(report.conflicts) == 1
    assert len(report.skipped_unsafe_paths) == 1
    assert report.total_entries == 3

    merged_contents = read_all_vpk_files(out_vpk)
    assert merged_contents["models/heroes_staging/abrams/abrams.vmdl_c"] == b"ABRAMS_SKIN"
    assert merged_contents["models/heroes_staging/haze/haze.vmdl_c"] == b"HAZE_SKIN"
    assert merged_contents["materials/shared.vmat_c"] == b"FROM_ABRAMS"
    assert "gameinfo.gi" not in merged_contents
