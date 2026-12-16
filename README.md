# Deadlock Roulette

Randomly fetch, cache, merge, and install **Deadlock** hero skin mods from [GameBanana](https://gamebanana.com/games/20948) for every character before launching Deadlock.

Every time you play, Deadlock Roulette rolls a fresh random skin under your chosen file-size limit (default **10 MB per skin**, adjustable) for all 44 Deadlock hero categories, merges them into a single clean `pakXX_dir.vpk` in `game/citadel/addons/`, and launches Deadlock.

## Live In-Game Verification

Merged single-VPK roulette pack (`pak90_dir.vpk`, 5 heroes merged with `--max-size-mb 10 --seed 2026`) verified in Deadlock Build 6913:

| Randomly Rolled Infernus (`Toothpaste infernus`) | Randomly Rolled Bebop (`Frogbop Recolor`) |
| --- | --- |
| ![Infernus random skin in-game](docs/images/ingame-infernus.png) | ![Bebop random skin in-game](docs/images/ingame-bebop.png) |

## Features

- **All 44 Deadlock Heroes via GameBanana API v11:** Automatically discovers every active hero skin subcategory under Deadlock's Skins section (`apiv11`, Game `20948`, Category `33295`).
- **Adjustable Per-Skin Size Limit:** Defaults to **10 MB** per skin (`--max-size-mb 10` or GUI slider), checked via API metadata *before* downloading a single byte. Set to `0` for unlimited.
- **SFW by Default:** Filters out NSFW / content-rated mods and obsolete mods by default, with toggles for `--allow-nsfw`, `--min-likes`, and hero/mod exclusions.
- **Single-VPK Merger (No Addon Clutter):** Downloads `.vpk`, `.zip`, `.rar`, and `.7z` archives (with automatic variant-folder selection and fallback rerolling if an archive has no `.vpk`), deduplicates identical blobs by SHA-256, and packs all heroes into **one** managed `pakXX_dir.vpk` without touching your other installed mods.
- **Local MD5 Cache:** Caches GameBanana metadata and downloaded archives in `%LOCALAPPDATA%\deadlock-roulette\cache\` so repeat rolls are fast and verifiable.
- **Multiplayer (MP) Safe:** Only enables the standard `SearchPaths` addon mount (`Game citadel/addons`, `Mod citadel`, `Write citadel`) in `gameinfo.gi` (creating a backup first) and **never** edits ConVars.
- **Desktop GUI & CLI:** Use the dark-themed Tkinter GUI (with per-hero **Lock**, **Reroll**, **Open on GameBanana**, and **Roll, Install & Launch Deadlock**) or automate via the CLI / Steam pre-launch script.

## Quick Start

### Windows Standalone App (Recommended)

1. Download `DeadlockRoulette-v1.0.0-windows.zip` from [Releases](../../releases).
2. Unzip the whole folder (keep `DeadlockRoulette.exe` next to its `_internal` folder) and run `DeadlockRoulette.exe`.
   - Windows SmartScreen may warn you because the app is unsigned — click **More info**, then **Run anyway**.
   - Checksums are provided in `SHA256SUMS.txt` on every release.

### From Source

Requires Python 3.10+ (zero third-party runtime dependencies — pure Python stdlib + built-in `tar` on Windows 10/11 for `.rar`/`.7z`).

```bash
git clone https://github.com/jordan-david-evans/deadlock-roulette.git
cd deadlock-roulette
uv sync --extra dev
```

### Desktop GUI

```bash
uv run deadlock-roulette-gui
```

Or double-click `launch-deadlock-roulette.bat` on Windows.

### Command-Line Interface

Roll random skins under 10 MB for **all 44 heroes**, merge into `citadel/addons/`, and launch Deadlock:

```bash
uv run deadlock-roulette roll --max-size-mb 10 --launch
```

Useful CLI options:

```bash
# Preview a roll across all heroes without downloading or installing
uv run deadlock-roulette roll --max-size-mb 10 --dry-run

# Reproducible roll with a custom seed and 5 MB per-skin limit
uv run deadlock-roulette roll --max-size-mb 5 --seed 2026 --launch

# Roll only specific heroes (or exclude specific heroes)
uv run deadlock-roulette roll --heroes "Abrams,Infernus,Bebop,Haze,Lash" --max-size-mb 10
uv run deadlock-roulette roll --exclude-heroes "Abrams,Warden" --launch

# Unlimited per-skin size + allow NSFW skins
uv run deadlock-roulette roll --max-size-mb 0 --allow-nsfw --launch

# Save your preferred defaults persistently
uv run deadlock-roulette config --max-size-mb 8 --min-likes 3

# Check Deadlock path, active roulette VPK, and cache size
uv run deadlock-roulette status

# Remove the installed roulette VPK (leaves your other mods untouched)
uv run deadlock-roulette clean

# List all 44 GameBanana Deadlock hero categories
uv run deadlock-roulette heroes

# Clear downloaded archive & metadata cache
uv run deadlock-roulette cache --clear
```

## How It Works

1. **Discover Heroes (`gamebanana.py`):** Queries `apiv11/Mod/Categories?_idCategoryRow=33295` to fetch all 44 Deadlock hero skin subcategories and their mod counts.
2. **Concurrent Roll (`roller.py`):** Samples random pages from `apiv11/Mod/Index` per hero, filters NSFW/obsolete/likes/exclusions, and inspects `apiv11/Mod/<id>/Files` to pick a clean archive `<= max_size_mb`.
3. **Cached Download & Extract (`downloader.py`, `extractor.py`):** Streams downloads with MD5 verification and size enforcement into the local cache, then extracts `.vpk` files from `.vpk`, `.zip`, `.rar`, or `.7z` archives. If a mod contains multiple variant subfolders, one variant is selected cleanly; if an archive has no valid `.vpk`, that hero is automatically rerolled.
4. **Deduplicating VPK v2 Merge (`vpk.py`, `merger.py`):** Rejects unsafe paths (never allows `gameinfo.gi` or executables), tracks any cross-skin path conflicts, deduplicates identical blobs by SHA-256, and writes a single valid Source 2 VPK v2 archive atomically.
5. **MP-Safe Install & Launch (`deadlock.py`):** Auto-detects Deadlock via Steam's `libraryfolders.vdf`, picks an unused high `pakXX_dir.vpk` slot (default `pak90_dir.vpk` and reuses its own tracked slot on future rolls), ensures the standard `SearchPaths` addon mount is enabled in `gameinfo.gi`, and launches Deadlock via Steam (`steam.exe -applaunch 1422450`).

## Development & Tests

```bash
uv run ruff check src tests
uv run pytest -v
uv run python tools/package_release.py
```

## Changelog

- **1.0.0** (2026-12-16)
  - First release: GameBanana API v11 randomizer for all 44 Deadlock heroes, adjustable per-skin size limit (default 10 MB), MD5 cache, `.vpk`/`.zip`/`.rar`/`.7z` extraction, SHA-256 deduplicating VPK v2 merger, MP-safe Deadlock installer & Steam launcher, CLI, and Tkinter desktop GUI.

## License

MIT — see [LICENSE](LICENSE). All hero skins remain the property of their respective GameBanana creators.
