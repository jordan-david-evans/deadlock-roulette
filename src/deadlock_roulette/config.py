"""User configuration persistence and defaults for Deadlock Roulette."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

GAME_ID_DEADLOCK = 20948
CATEGORY_ID_SKINS = 33295
STEAM_APP_ID_DEADLOCK = 1422450
DEFAULT_ROULETTE_PAK_SLOT = 90
DEFAULT_MAX_SIZE_MB = 10.0


def default_data_dir() -> Path:
    """Return platform-appropriate persistent data directory."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "deadlock-roulette"
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "deadlock-roulette"
    return Path.home() / ".local" / "share" / "deadlock-roulette"


@dataclass
class RouletteConfig:
    """Adjustable settings for rolling, caching, merging, and launching."""

    max_size_mb: float = DEFAULT_MAX_SIZE_MB
    allow_nsfw: bool = False
    exclude_obsolete: bool = True
    min_likes: int = 0
    max_workers: int = 6
    max_page_attempts: int = 4
    pak_slot: int | None = None
    deadlock_dir: str = ""
    cache_dir: str = ""
    excluded_heroes: list[str] = field(default_factory=list)
    excluded_mod_ids: list[int] = field(default_factory=list)
    launch_args: list[str] = field(default_factory=list)
    auto_enable_addons: bool = True

    @property
    def max_size_bytes(self) -> int | None:
        """Maximum allowed file size in bytes, or None if unlimited (<= 0)."""
        if self.max_size_mb <= 0:
            return None
        return int(self.max_size_mb * 1024 * 1024)

    def resolved_cache_dir(self) -> Path:
        if self.cache_dir:
            return Path(self.cache_dir)
        return default_data_dir() / "cache"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RouletteConfig:
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return cls(**filtered)


def default_config_path() -> Path:
    return default_data_dir() / "config.json"


def load_config(path: Path | None = None) -> RouletteConfig:
    cfg_path = path or default_config_path()
    if not cfg_path.is_file():
        return RouletteConfig()
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return RouletteConfig.from_dict(raw)
    except (OSError, ValueError, TypeError):
        pass
    return RouletteConfig()


def save_config(config: RouletteConfig, path: Path | None = None) -> Path:
    cfg_path = path or default_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(config.to_dict(), indent=2) + "\n", encoding="utf-8")
    return cfg_path
