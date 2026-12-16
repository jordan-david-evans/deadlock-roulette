"""Core data models for Deadlock Roulette."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class HeroCategory:
    """A Deadlock hero skin subcategory on GameBanana."""

    category_id: int
    name: str
    item_count: int
    url: str = ""
    icon_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HeroCategory:
        return cls(
            category_id=int(data["category_id"]),
            name=str(data["name"]),
            item_count=int(data.get("item_count", 0)),
            url=str(data.get("url", "")),
            icon_url=str(data.get("icon_url", "")),
        )


@dataclass(frozen=True)
class ModFile:
    """A downloadable file attached to a GameBanana mod."""

    file_id: int
    filename: str
    filesize: int
    download_url: str
    md5: str = ""
    av_result: str = ""
    analysis_result: str = ""
    is_archived: bool = False
    version: str = ""

    @property
    def size_mb(self) -> float:
        return self.filesize / (1024 * 1024)

    @property
    def extension(self) -> str:
        lower = self.filename.lower()
        for multi in (".tar.gz", ".tar.bz2", ".tar.xz"):
            if lower.endswith(multi):
                return multi
        dot = lower.rfind(".")
        return lower[dot:] if dot != -1 else ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ModFile:
        return cls(
            file_id=int(data["file_id"]),
            filename=str(data["filename"]),
            filesize=int(data["filesize"]),
            download_url=str(data["download_url"]),
            md5=str(data.get("md5", "")),
            av_result=str(data.get("av_result", "")),
            analysis_result=str(data.get("analysis_result", "")),
            is_archived=bool(data.get("is_archived", False)),
            version=str(data.get("version", "")),
        )


@dataclass(frozen=True)
class ModCandidate:
    """A GameBanana skin mod record."""

    mod_id: int
    name: str
    hero_name: str
    hero_category_id: int
    profile_url: str
    author: str = ""
    likes: int = 0
    views: int = 0
    is_nsfw: bool = False
    is_obsolete: bool = False
    has_files: bool = True
    thumbnail_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ModCandidate:
        return cls(
            mod_id=int(data["mod_id"]),
            name=str(data["name"]),
            hero_name=str(data["hero_name"]),
            hero_category_id=int(data["hero_category_id"]),
            profile_url=str(data["profile_url"]),
            author=str(data.get("author", "")),
            likes=int(data.get("likes", 0)),
            views=int(data.get("views", 0)),
            is_nsfw=bool(data.get("is_nsfw", False)),
            is_obsolete=bool(data.get("is_obsolete", False)),
            has_files=bool(data.get("has_files", True)),
            thumbnail_url=str(data.get("thumbnail_url", "")),
        )


@dataclass
class RolledSkin:
    """A chosen skin mod + specific downloadable file for one hero."""

    hero: HeroCategory
    mod: ModCandidate
    file: ModFile
    locked: bool = False
    status: str = "rolled"
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "hero": self.hero.to_dict(),
            "mod": self.mod.to_dict(),
            "file": self.file.to_dict(),
            "locked": self.locked,
            "status": self.status,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RolledSkin:
        return cls(
            hero=HeroCategory.from_dict(data["hero"]),
            mod=ModCandidate.from_dict(data["mod"]),
            file=ModFile.from_dict(data["file"]),
            locked=bool(data.get("locked", False)),
            status=str(data.get("status", "rolled")),
            error=str(data.get("error", "")),
        )


@dataclass
class RollResult:
    """Result of rolling random skins across heroes."""

    picks: dict[str, RolledSkin] = field(default_factory=dict)
    skipped_heroes: dict[str, str] = field(default_factory=dict)
    seed: int | None = None

    @property
    def total_bytes(self) -> int:
        return sum(pick.file.filesize for pick in self.picks.values())

    @property
    def total_mb(self) -> float:
        return self.total_bytes / (1024 * 1024)


@dataclass
class MergeReport:
    """Summary of merging downloaded hero skin VPKs into one roulette VPK."""

    output_vpk: str
    included_heroes: list[str] = field(default_factory=list)
    failed_heroes: dict[str, str] = field(default_factory=dict)
    total_entries: int = 0
    unique_blobs: int = 0
    conflicts: list[str] = field(default_factory=list)
    skipped_unsafe_paths: list[str] = field(default_factory=list)
    output_size_bytes: int = 0
