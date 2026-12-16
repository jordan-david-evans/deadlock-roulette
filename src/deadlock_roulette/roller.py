"""Randomized per-hero skin selection engine."""

from __future__ import annotations

import hashlib
import math
import random
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

from deadlock_roulette.config import RouletteConfig
from deadlock_roulette.gamebanana import GameBananaClient, GameBananaError, select_eligible_file
from deadlock_roulette.models import HeroCategory, ModCandidate, RolledSkin, RollResult

PER_PAGE = 50
ProgressCallback = Callable[[int, int, str, RolledSkin | None], None]


def _candidate_allowed(
    mod: ModCandidate,
    config: RouletteConfig,
    excluded_mod_ids: set[int],
) -> bool:
    if not mod.has_files:
        return False
    if mod.mod_id in excluded_mod_ids:
        return False
    if config.exclude_obsolete and mod.is_obsolete:
        return False
    if not config.allow_nsfw and mod.is_nsfw:
        return False
    return not (config.min_likes > 0 and mod.likes < config.min_likes)


def _hero_rng(seed: int | None, hero_name: str) -> random.Random:
    if seed is None:
        return random.Random()
    digest = hashlib.sha256(f"{seed}:{hero_name}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


class SkinRoller:
    """Selects random eligible GameBanana skins for each Deadlock hero."""

    def __init__(self, client: GameBananaClient) -> None:
        self.client = client

    def roll_hero(
        self,
        hero: HeroCategory,
        config: RouletteConfig,
        rng: random.Random | None = None,
        extra_excluded_mod_ids: set[int] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> RolledSkin | None:
        """Pick one random skin under config constraints for a single hero."""
        rng = rng or random.Random()
        excluded_ids = set(config.excluded_mod_ids)
        if extra_excluded_mod_ids:
            excluded_ids.update(extra_excluded_mod_ids)

        total_pages = max(1, math.ceil(hero.item_count / PER_PAGE))
        pages = list(range(1, total_pages + 1))
        rng.shuffle(pages)
        pages = pages[: max(1, config.max_page_attempts)]

        max_bytes = config.max_size_bytes

        for page in pages:
            if cancel_event is not None and cancel_event.is_set():
                return None

            candidates, _ = self.client.fetch_category_mods(
                category_id=hero.category_id,
                hero_name=hero.name,
                page=page,
                per_page=PER_PAGE,
            )
            eligible_mods = [
                mod for mod in candidates if _candidate_allowed(mod, config, excluded_ids)
            ]
            rng.shuffle(eligible_mods)

            for mod in eligible_mods:
                if cancel_event is not None and cancel_event.is_set():
                    return None
                try:
                    files = self.client.fetch_mod_files(mod.mod_id)
                except GameBananaError:
                    continue
                chosen_file = select_eligible_file(files, max_size_bytes=max_bytes)
                if chosen_file is not None:
                    return RolledSkin(hero=hero, mod=mod, file=chosen_file, status="rolled")

        return None

    def roll_all(
        self,
        config: RouletteConfig,
        heroes: list[HeroCategory] | None = None,
        locked_picks: dict[str, RolledSkin] | None = None,
        seed: int | None = None,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> RollResult:
        """Roll one random skin for every non-excluded hero concurrently."""
        all_heroes = heroes if heroes is not None else self.client.fetch_hero_categories()
        excluded_names = {h.strip().lower() for h in config.excluded_heroes}
        locked_map = locked_picks or {}

        result = RollResult(seed=seed)
        to_roll: list[HeroCategory] = []

        for hero in all_heroes:
            if hero.name.lower() in excluded_names:
                result.skipped_heroes[hero.name] = "excluded by user"
                continue
            if hero.name in locked_map:
                result.picks[hero.name] = locked_map[hero.name]
                continue
            to_roll.append(hero)

        total = len(to_roll)
        completed = 0

        if not to_roll:
            return result

        workers = max(1, min(config.max_workers, total))

        def _worker(hero: HeroCategory) -> tuple[HeroCategory, RolledSkin | None, str]:
            try:
                pick = self.roll_hero(
                    hero=hero,
                    config=config,
                    rng=_hero_rng(seed, hero.name),
                    cancel_event=cancel_event,
                )
                if pick is None:
                    reason = (
                        "cancelled"
                        if cancel_event is not None and cancel_event.is_set()
                        else f"no matching skin <= {config.max_size_mb:g} MB"
                    )
                    return hero, None, reason
                return hero, pick, ""
            except Exception as exc:  # noqa: BLE001
                return hero, None, str(exc)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_worker, hero): hero for hero in to_roll}
            for fut in as_completed(futures):
                hero, pick, err = fut.result()
                completed += 1
                if pick is not None:
                    result.picks[hero.name] = pick
                else:
                    result.skipped_heroes[hero.name] = err
                if progress_callback is not None:
                    progress_callback(completed, total, hero.name, pick)

        # Keep picks sorted alphabetically by hero name for clean display
        result.picks = dict(sorted(result.picks.items(), key=lambda kv: kv[0].lower()))
        return result
