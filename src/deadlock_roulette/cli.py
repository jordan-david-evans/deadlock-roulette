"""Command-line interface for Deadlock Roulette."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from deadlock_roulette import __version__
from deadlock_roulette.config import RouletteConfig, default_data_dir, load_config, save_config
from deadlock_roulette.deadlock import (
    DeadlockNotFoundError,
    clean_installed_roulette,
    ensure_addons_enabled,
    find_deadlock_root,
    is_addons_enabled,
    launch_deadlock,
    load_manifest,
    pick_roulette_vpk_path,
    save_manifest,
)
from deadlock_roulette.downloader import SkinDownloader
from deadlock_roulette.gamebanana import GameBananaClient
from deadlock_roulette.merger import merge_rolled_skins
from deadlock_roulette.roller import SkinRoller


def _format_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _print_roll_table(picks: dict, skipped: dict) -> None:
    if picks:
        print(f"\n{'Hero':<18} {'Size':>9}  {'Skin Mod':<42} {'Author':<18}")
        print("-" * 92)
        for hero_name, pick in picks.items():
            name = pick.mod.name
            if len(name) > 40:
                name = name[:37] + "..."
            author = pick.mod.author[:16]
            print(f"{hero_name:<18} {pick.file.size_mb:>6.2f} MB  {name:<42} {author:<18}")
        total = sum(p.file.filesize for p in picks.values())
        print("-" * 92)
        print(f"Selected {len(picks)} hero skins ({_format_mb(total)} total download size).")
    if skipped:
        print(f"\nSkipped {len(skipped)} heroes:")
        for hero_name, reason in sorted(skipped.items()):
            print(f"  - {hero_name}: {reason}")


def _cmd_heroes(args: argparse.Namespace, config: RouletteConfig) -> int:
    client = GameBananaClient(cache_dir=config.resolved_cache_dir())
    heroes = client.fetch_hero_categories(use_cache=not args.refresh)
    if args.json:
        print(json.dumps([h.to_dict() for h in heroes], indent=2))
        return 0
    print(f"Found {len(heroes)} Deadlock hero skin categories on GameBanana:\n")
    for h in heroes:
        print(f"  {h.name:<20} ({h.item_count:>4} skins)  cat={h.category_id}")
    return 0


def _cmd_status(args: argparse.Namespace, config: RouletteConfig) -> int:
    data_dir = default_data_dir()
    cache_dir = config.resolved_cache_dir()
    manifest = load_manifest(data_dir)

    deadlock_root: Path | None = None
    addons_on = False
    try:
        deadlock_root = find_deadlock_root(args.deadlock_dir or config.deadlock_dir or None)
        addons_on = is_addons_enabled(deadlock_root)
    except DeadlockNotFoundError:
        pass

    info = {
        "version": __version__,
        "deadlock_root": str(deadlock_root) if deadlock_root else None,
        "addons_enabled": addons_on,
        "max_size_mb": config.max_size_mb,
        "allow_nsfw": config.allow_nsfw,
        "cache_dir": str(cache_dir),
        "cache_size_bytes": _dir_size_bytes(cache_dir),
        "active_roll": manifest,
    }
    if args.json:
        print(json.dumps(info, indent=2))
        return 0

    print(f"Deadlock Roulette v{__version__}")
    print(f"  Deadlock dir  : {deadlock_root or 'Not detected (use --deadlock-dir)'}")
    print(f"  Addons mount  : {'Enabled' if addons_on else 'Not enabled'}")
    print(f"  Max skin size : {config.max_size_mb:g} MB {'(unlimited)' if config.max_size_mb <= 0 else ''}")
    print(f"  Allow NSFW    : {'Yes' if config.allow_nsfw else 'No'}")
    print(f"  Cache         : {cache_dir} ({_format_mb(_dir_size_bytes(cache_dir))})")
    if manifest:
        print(f"  Active VPK    : {manifest.get('vpk_path')}")
        print(
            f"  Active skins  : {len(manifest.get('included_heroes', []))} heroes "
            f"({_format_mb(int(manifest.get('output_size_bytes', 0)))}) "
            f"installed {manifest.get('installed_at')}"
        )
    else:
        print("  Active VPK    : None installed")
    return 0


def _cmd_clean(args: argparse.Namespace, config: RouletteConfig) -> int:
    removed = clean_installed_roulette(data_dir=default_data_dir())
    if removed:
        for p in removed:
            print(f"Removed {p}")
    else:
        print("No active Deadlock Roulette VPK found.")
    return 0


def _cmd_cache(args: argparse.Namespace, config: RouletteConfig) -> int:
    cache_dir = config.resolved_cache_dir()
    size = _dir_size_bytes(cache_dir)
    if args.clear:
        if cache_dir.exists():
            shutil.rmtree(cache_dir, ignore_errors=True)
        print(f"Cleared cache ({_format_mb(size)}) at {cache_dir}")
        return 0
    print(f"Cache directory: {cache_dir} ({_format_mb(size)})")
    return 0


def _cmd_config(args: argparse.Namespace, config: RouletteConfig) -> int:
    changed = False
    if args.max_size_mb is not None:
        config.max_size_mb = args.max_size_mb
        changed = True
    if args.allow_nsfw is not None:
        config.allow_nsfw = args.allow_nsfw
        changed = True
    if args.min_likes is not None:
        config.min_likes = args.min_likes
        changed = True
    if args.deadlock_dir is not None:
        config.deadlock_dir = args.deadlock_dir
        changed = True
    if args.pak_slot is not None:
        config.pak_slot = args.pak_slot if args.pak_slot > 0 else None
        changed = True
    if changed:
        saved = save_config(config)
        print(f"Saved config to {saved}")
    print(json.dumps(config.to_dict(), indent=2))
    return 0


def _cmd_roll(args: argparse.Namespace, config: RouletteConfig) -> int:
    if args.max_size_mb is not None:
        config.max_size_mb = args.max_size_mb
    if args.allow_nsfw:
        config.allow_nsfw = True
    elif args.sfw:
        config.allow_nsfw = False
    if args.include_obsolete:
        config.exclude_obsolete = False
    if args.min_likes is not None:
        config.min_likes = args.min_likes
    if args.workers is not None:
        config.max_workers = max(1, args.workers)
    if args.exclude_heroes:
        extra = [h.strip() for h in args.exclude_heroes.split(",") if h.strip()]
        config.excluded_heroes = list({*config.excluded_heroes, *extra})

    cache_dir = config.resolved_cache_dir()
    client = GameBananaClient(cache_dir=cache_dir)
    roller = SkinRoller(client)

    all_heroes = client.fetch_hero_categories()
    if args.heroes:
        wanted = {h.strip().lower() for h in args.heroes.split(",") if h.strip()}
        selected_heroes = [h for h in all_heroes if h.name.lower() in wanted]
        if not selected_heroes:
            print(f"No matching heroes found for: {args.heroes}", file=sys.stderr)
            return 2
    else:
        selected_heroes = all_heroes

    limit_label = f"<= {config.max_size_mb:g} MB" if config.max_size_mb > 0 else "unlimited size"
    if not args.json:
        print(f"Rolling random skins ({limit_label}) for {len(selected_heroes)} heroes...")

    def _on_roll_progress(done: int, total: int, hero_name: str, pick: object) -> None:
        if not args.json:
            status = "OK" if pick is not None else "skip"
            print(f"  [{done:>2}/{total}] {hero_name:<18} ({status})", flush=True)

    roll_result = roller.roll_all(
        config=config,
        heroes=selected_heroes,
        seed=args.seed,
        progress_callback=_on_roll_progress,
    )

    if args.dry_run:
        if args.json:
            print(
                json.dumps(
                    {
                        "seed": roll_result.seed,
                        "picks": {k: v.to_dict() for k, v in roll_result.picks.items()},
                        "skipped": roll_result.skipped_heroes,
                    },
                    indent=2,
                )
            )
        else:
            _print_roll_table(roll_result.picks, roll_result.skipped_heroes)
        return 0

    if not roll_result.picks:
        print("No eligible skins were found for any hero.", file=sys.stderr)
        return 1

    deadlock_root: Path | None = None
    if args.output:
        output_vpk = Path(args.output).resolve()
    else:
        deadlock_root = find_deadlock_root(args.deadlock_dir or config.deadlock_dir or None)
        output_vpk = pick_roulette_vpk_path(
            deadlock_root,
            preferred_slot=args.pak_slot or config.pak_slot,
            data_dir=default_data_dir(),
        )

    if not args.json:
        _print_roll_table(roll_result.picks, roll_result.skipped_heroes)
        print(f"\nDownloading, extracting, and merging skins into {output_vpk}...")

    downloader = SkinDownloader(cache_dir=cache_dir)

    def _on_merge_progress(done: int, total: int, hero_name: str, msg: str) -> None:
        if not args.json:
            print(f"  [{done:>2}/{total}] {hero_name:<18} {msg}", flush=True)

    report = merge_rolled_skins(
        picks=roll_result.picks,
        output_vpk=output_vpk,
        downloader=downloader,
        config=config,
        roller=roller,
        progress_callback=_on_merge_progress,
    )

    if deadlock_root is not None and not args.no_install:
        if config.auto_enable_addons:
            modified = ensure_addons_enabled(deadlock_root)
            if modified and not args.json:
                print("Enabled MP-safe citadel/addons SearchPaths mount in gameinfo.gi.")
        save_manifest(
            vpk_path=output_vpk,
            picks=roll_result.picks,
            report=report,
            max_size_mb=config.max_size_mb,
            seed=roll_result.seed,
            data_dir=default_data_dir(),
        )

    if args.json:
        print(
            json.dumps(
                {
                    "output_vpk": report.output_vpk,
                    "included_heroes": report.included_heroes,
                    "failed_heroes": report.failed_heroes,
                    "total_entries": report.total_entries,
                    "unique_blobs": report.unique_blobs,
                    "output_size_bytes": report.output_size_bytes,
                    "conflicts": len(report.conflicts),
                },
                indent=2,
            )
        )
    else:
        print(
            f"\nBuilt {output_vpk.name}: {len(report.included_heroes)} heroes merged, "
            f"{report.total_entries} files ({report.unique_blobs} unique blobs), "
            f"{_format_mb(report.output_size_bytes)}."
        )
        if report.failed_heroes:
            print(f"Failed ({len(report.failed_heroes)}): {', '.join(sorted(report.failed_heroes))}")

    if args.launch:
        launched = launch_deadlock(deadlock_root=deadlock_root, extra_args=config.launch_args)
        if not args.json:
            print(f"Launched Deadlock: {launched}")

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deadlock-roulette",
        description="Randomly fetch, merge, and install GameBanana hero skins before launching Deadlock.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command")

    # roll
    p_roll = sub.add_parser("roll", help="Roll random skins for Deadlock heroes, merge VPK, and optionally launch")
    p_roll.add_argument("--max-size-mb", type=float, default=None, help="Max archive size per skin in MB (0 = unlimited, default 10)")
    p_roll.add_argument("--allow-nsfw", action="store_true", help="Include NSFW / content-rated skins")
    p_roll.add_argument("--sfw", action="store_true", help="Exclude NSFW skins (default)")
    p_roll.add_argument("--include-obsolete", action="store_true", help="Allow mods flagged obsolete")
    p_roll.add_argument("--min-likes", type=int, default=None, help="Minimum GameBanana likes")
    p_roll.add_argument("--heroes", type=str, default="", help="Comma-separated hero subset (default: all heroes)")
    p_roll.add_argument("--exclude-heroes", type=str, default="", help="Comma-separated hero names to skip")
    p_roll.add_argument("--seed", type=int, default=None, help="Random seed for reproducible rolls")
    p_roll.add_argument("--workers", type=int, default=None, help="Concurrent API workers (default 6)")
    p_roll.add_argument("--dry-run", action="store_true", help="Roll skins and print table without downloading/merging")
    p_roll.add_argument("--output", type=str, default="", help="Write merged VPK to a custom file path")
    p_roll.add_argument("--pak-slot", type=int, default=None, help="Override pakXX_dir.vpk slot (1-99)")
    p_roll.add_argument("--no-install", action="store_true", help="Do not touch gameinfo.gi or save active manifest")
    p_roll.add_argument("--launch", action="store_true", help="Launch Deadlock after installing skins")
    p_roll.add_argument("--deadlock-dir", type=str, default="", help="Path to Deadlock root folder")
    p_roll.add_argument("--json", action="store_true", help="Output JSON summary")

    # heroes
    p_heroes = sub.add_parser("heroes", help="List Deadlock hero skin categories from GameBanana")
    p_heroes.add_argument("--refresh", action="store_true", help="Bypass local category cache")
    p_heroes.add_argument("--json", action="store_true", help="Output JSON")

    # status
    p_status = sub.add_parser("status", help="Show Deadlock detection, active roulette VPK, and cache stats")
    p_status.add_argument("--deadlock-dir", type=str, default="", help="Path to Deadlock root folder")
    p_status.add_argument("--json", action="store_true", help="Output JSON")

    # clean
    sub.add_parser("clean", help="Remove the installed Deadlock Roulette VPK")

    # cache
    p_cache = sub.add_parser("cache", help="Inspect or clear the local skin cache")
    p_cache.add_argument("--clear", action="store_true", help="Delete all cached downloads and metadata")

    # config
    p_cfg = sub.add_parser("config", help="View or save default settings")
    p_cfg.add_argument("--max-size-mb", type=float, default=None, help="Default max size per skin in MB")
    p_cfg.add_argument("--allow-nsfw", action=argparse.BooleanOptionalAction, default=None, help="Allow NSFW skins")
    p_cfg.add_argument("--min-likes", type=int, default=None, help="Default minimum likes")
    p_cfg.add_argument("--deadlock-dir", type=str, default=None, help="Default Deadlock install directory")
    p_cfg.add_argument("--pak-slot", type=int, default=None, help="Default pak slot (0 = auto)")

    # gui
    sub.add_parser("gui", help="Open the Deadlock Roulette desktop GUI")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = load_config()

    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "roll":
        return _cmd_roll(args, config)
    if args.command == "heroes":
        return _cmd_heroes(args, config)
    if args.command == "status":
        return _cmd_status(args, config)
    if args.command == "clean":
        return _cmd_clean(args, config)
    if args.command == "cache":
        return _cmd_cache(args, config)
    if args.command == "config":
        return _cmd_config(args, config)
    if args.command == "gui":
        from deadlock_roulette.gui import main as gui_main

        gui_main()
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
