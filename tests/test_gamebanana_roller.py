"""Unit tests for GameBananaClient and SkinRoller with mocked HTTP."""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path
from typing import Any

from deadlock_roulette.config import RouletteConfig
from deadlock_roulette.gamebanana import GameBananaClient, select_eligible_file
from deadlock_roulette.models import HeroCategory, ModCandidate, ModFile, RolledSkin
from deadlock_roulette.roller import SkinRoller


def _make_mock_http(routes: dict[str, Any]) -> tuple[list[str], Any]:
    calls: list[str] = []

    def fake_get(url: str, timeout: float) -> bytes:
        calls.append(url)
        for prefix, payload in routes.items():
            if prefix in url:
                if isinstance(payload, Exception):
                    raise payload
                if callable(payload):
                    return json.dumps(payload(url)).encode("utf-8")
                return json.dumps(payload).encode("utf-8")
        raise AssertionError(f"Unmocked URL: {url}")

    return calls, fake_get


def test_select_eligible_file_size_and_priority() -> None:
    files = [
        ModFile(1, "huge.vpk", 15 * 1024 * 1024, "https://gb/1", av_result="clean"),
        ModFile(2, "archive.rar", 4 * 1024 * 1024, "https://gb/2", av_result="clean"),
        ModFile(3, "skin.zip", 8 * 1024 * 1024, "https://gb/3", av_result="clean"),
        ModFile(4, "infected.vpk", 1 * 1024 * 1024, "https://gb/4", av_result="infected"),
        ModFile(5, "readme.txt", 1024, "https://gb/5", av_result="clean"),
    ]
    # Under 10 MB, .zip beats .rar even if larger, and infected/huge/txt are skipped
    chosen = select_eligible_file(files, max_size_bytes=10 * 1024 * 1024)
    assert chosen is not None
    assert chosen.file_id == 3

    # Under 5 MB, only the 4 MB .rar fits
    chosen_small = select_eligible_file(files, max_size_bytes=5 * 1024 * 1024)
    assert chosen_small is not None
    assert chosen_small.file_id == 2

    # Unlimited (None), the 15 MB .vpk wins by extension priority
    chosen_unlim = select_eligible_file(files, max_size_bytes=None)
    assert chosen_unlim is not None
    assert chosen_unlim.file_id == 1


def test_fetch_hero_categories_and_cache(tmp_path: Path) -> None:
    payload = [
        {"_idRow": 33306, "_sName": "Abrams", "_nItemCount": 146, "_bIsObsolete": False, "_sUrl": "https://gb/33306"},
        {"_idRow": 99999, "_sName": "EmptyHero", "_nItemCount": 0, "_bIsObsolete": False},
        {"_idRow": 88888, "_sName": "OldHero", "_nItemCount": 10, "_bIsObsolete": True},
    ]
    calls, fake_get = _make_mock_http({"Mod/Categories": payload})
    client = GameBananaClient(cache_dir=tmp_path, http_get=fake_get)

    heroes1 = client.fetch_hero_categories()
    assert len(heroes1) == 1
    assert heroes1[0].name == "Abrams"
    assert len(calls) == 1

    # Second call hits disk cache
    heroes2 = client.fetch_hero_categories()
    assert heroes2 == heroes1
    assert len(calls) == 1


def test_roller_filters_nsfw_obsolete_and_size(tmp_path: Path) -> None:
    routes = {
        "Mod/Categories": [
            {"_idRow": 33306, "_sName": "Abrams", "_nItemCount": 3, "_bIsObsolete": False},
            {"_idRow": 33311, "_sName": "Haze", "_nItemCount": 2, "_bIsObsolete": False},
        ],
        "Generic_Category%5D=33306": {
            "_aMetadata": {"_nRecordCount": 3},
            "_aRecords": [
                {
                    "_idRow": 101,
                    "_sName": "NSFW Abrams",
                    "_bHasFiles": True,
                    "_bHasContentRatings": True,
                    "_sInitialVisibility": "hide",
                    "_aSubmitter": {"_sName": "A"},
                },
                {
                    "_idRow": 102,
                    "_sName": "Huge Abrams",
                    "_bHasFiles": True,
                    "_bHasContentRatings": False,
                    "_sInitialVisibility": "show",
                    "_aSubmitter": {"_sName": "B"},
                },
                {
                    "_idRow": 103,
                    "_sName": "Compact Abrams",
                    "_bHasFiles": True,
                    "_bHasContentRatings": False,
                    "_sInitialVisibility": "show",
                    "_nLikeCount": 12,
                    "_aSubmitter": {"_sName": "C"},
                },
            ],
        },
        "Generic_Category%5D=33311": {
            "_aMetadata": {"_nRecordCount": 2},
            "_aRecords": [
                {
                    "_idRow": 201,
                    "_sName": "Obsolete Haze",
                    "_bHasFiles": True,
                    "_bIsObsolete": True,
                    "_aSubmitter": {"_sName": "D"},
                },
                {
                    "_idRow": 202,
                    "_sName": "Sleek Haze",
                    "_bHasFiles": True,
                    "_bIsObsolete": False,
                    "_nLikeCount": 5,
                    "_aSubmitter": {"_sName": "E"},
                },
            ],
        },
        "Mod/102/Files": [
            {"_idRow": 1002, "_sFile": "huge.zip", "_nFilesize": 25 * 1024 * 1024, "_sDownloadUrl": "https://gb/dl/1002", "_sAvResult": "clean"},
        ],
        "Mod/103/Files": [
            {"_idRow": 1003, "_sFile": "compact.vpk", "_nFilesize": 4 * 1024 * 1024, "_sDownloadUrl": "https://gb/dl/1003", "_sAvResult": "clean"},
        ],
        "Mod/202/Files": [
            {"_idRow": 2002, "_sFile": "sleek.zip", "_nFilesize": 3 * 1024 * 1024, "_sDownloadUrl": "https://gb/dl/2002", "_sAvResult": "clean"},
        ],
    }
    _, fake_get = _make_mock_http(routes)
    client = GameBananaClient(cache_dir=tmp_path, http_get=fake_get)
    roller = SkinRoller(client)

    cfg = RouletteConfig(max_size_mb=10.0, allow_nsfw=False, exclude_obsolete=True)
    res = roller.roll_all(cfg, seed=7)

    assert set(res.picks.keys()) == {"Abrams", "Haze"}
    assert res.picks["Abrams"].mod.mod_id == 103
    assert res.picks["Haze"].mod.mod_id == 202


def test_roller_respects_locked_and_excluded(tmp_path: Path) -> None:
    hero_a = HeroCategory(33306, "Abrams", 1)
    hero_b = HeroCategory(33311, "Haze", 1)
    locked = RolledSkin(
        hero=hero_a,
        mod=ModCandidate(999, "Pinned Skin", "Abrams", 33306, "https://gb/999"),
        file=ModFile(9991, "pin.vpk", 1024, "https://gb/dl/9991"),
        locked=True,
    )
    _, fake_get = _make_mock_http({})
    roller = SkinRoller(GameBananaClient(cache_dir=tmp_path, http_get=fake_get))
    cfg = RouletteConfig(excluded_heroes=["Haze"])
    res = roller.roll_all(cfg, heroes=[hero_a, hero_b], locked_picks={"Abrams": locked})

    assert res.picks["Abrams"].mod.mod_id == 999
    assert "Haze" in res.skipped_heroes


def test_retry_on_http_429() -> None:
    attempts = {"n": 0}

    def flaky_get(url: str, timeout: float) -> bytes:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
        return json.dumps([{"_idRow": 1, "_sName": "Abrams", "_nItemCount": 5}]).encode("utf-8")

    client = GameBananaClient(http_get=flaky_get, sleep_fn=lambda _: None)
    heroes = client.fetch_hero_categories(use_cache=False)
    assert attempts["n"] == 2
    assert len(heroes) == 1
