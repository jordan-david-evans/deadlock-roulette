"""GameBanana API v11 client with polite retries and local metadata caching."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from deadlock_roulette import __version__
from deadlock_roulette.config import CATEGORY_ID_SKINS
from deadlock_roulette.models import HeroCategory, ModCandidate, ModFile

API_BASE = "https://gamebanana.com/apiv11"
USER_AGENT = f"deadlock-roulette/{__version__} (+https://github.com/jordan-david-evans/deadlock-roulette)"

SUPPORTED_ARCHIVE_EXTENSIONS = (
    ".vpk",
    ".zip",
    ".7z",
    ".rar",
    ".tar",
    ".tar.gz",
    ".tgz",
    ".tar.bz2",
    ".tar.xz",
)

EXTENSION_PRIORITY = {
    ".vpk": 0,
    ".zip": 1,
    ".7z": 2,
    ".rar": 3,
}

BLOCKED_AV_RESULTS = {"infected", "dangerous", "malware", "suspicious"}

CATEGORIES_CACHE_TTL = 6 * 3600
INDEX_PAGE_CACHE_TTL = 30 * 60
FILES_CACHE_TTL = 24 * 3600


class GameBananaError(RuntimeError):
    """Raised when a GameBanana API request fails."""


def _default_http_get(url: str, timeout: float = 20.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def select_eligible_file(
    files: list[ModFile],
    max_size_bytes: int | None,
    supported_extensions: tuple[str, ...] = SUPPORTED_ARCHIVE_EXTENSIONS,
) -> ModFile | None:
    """Pick the best downloadable file matching size, safety, and format rules."""
    eligible: list[ModFile] = []
    for mf in files:
        if mf.is_archived:
            continue
        if mf.av_result.lower() in BLOCKED_AV_RESULTS:
            continue
        if mf.filesize <= 0:
            continue
        if max_size_bytes is not None and mf.filesize > max_size_bytes:
            continue
        if mf.extension not in supported_extensions:
            continue
        eligible.append(mf)

    if not eligible:
        return None

    eligible.sort(
        key=lambda f: (
            EXTENSION_PRIORITY.get(f.extension, 9),
            0 if f.av_result.lower() == "clean" else 1,
            f.filesize,
        )
    )
    return eligible[0]


def _extract_thumbnail_url(record: dict[str, Any]) -> str:
    media = record.get("_aPreviewMedia")
    if not isinstance(media, dict):
        return ""
    images = media.get("_aImages")
    if not isinstance(images, list) or not images:
        return ""
    first = images[0]
    if not isinstance(first, dict):
        return ""
    base = str(first.get("_sBaseUrl", "")).rstrip("/")
    fname = str(first.get("_sFile220") or first.get("_sFile100") or first.get("_sFile") or "")
    if base and fname:
        return f"{base}/{fname}"
    return ""


class GameBananaClient:
    """Client for GameBanana API v11 Deadlock skin queries."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        timeout: float = 20.0,
        max_retries: int = 3,
        http_get: Callable[[str, float], bytes] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cache_dir = cache_dir
        self.timeout = timeout
        self.max_retries = max_retries
        self._http_get = http_get or _default_http_get
        self._sleep = sleep_fn
        self._meta_dir = (cache_dir / "meta") if cache_dir is not None else None

    def _cache_read(self, key: str, ttl_seconds: float) -> Any | None:
        if self._meta_dir is None:
            return None
        path = self._meta_dir / f"{key}.json"
        if not path.is_file():
            return None
        try:
            age = time.time() - path.stat().st_mtime
            if age > ttl_seconds:
                return None
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _cache_write(self, key: str, payload: Any) -> None:
        if self._meta_dir is None:
            return
        try:
            self._meta_dir.mkdir(parents=True, exist_ok=True)
            path = self._meta_dir / f"{key}.json"
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{API_BASE}/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"

        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                raw = self._http_get(url, self.timeout)
                return json.loads(raw.decode("utf-8"))
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < self.max_retries:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    delay = float(retry_after) if retry_after and retry_after.isdigit() else 0.75 * (2**attempt)
                    self._sleep(delay)
                    continue
                raise GameBananaError(f"HTTP {exc.code} from {url}") from exc
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                last_exc = exc
                if attempt + 1 < self.max_retries:
                    self._sleep(0.5 * (2**attempt))
                    continue
                raise GameBananaError(f"Request failed for {url}: {exc}") from exc

        raise GameBananaError(f"Request failed for {url}: {last_exc}")

    def fetch_hero_categories(
        self,
        skins_category_id: int = CATEGORY_ID_SKINS,
        use_cache: bool = True,
    ) -> list[HeroCategory]:
        """Return all non-empty, non-obsolete Deadlock hero skin subcategories."""
        cache_key = f"hero_categories_{skins_category_id}"
        data = self._cache_read(cache_key, CATEGORIES_CACHE_TTL) if use_cache else None
        if data is None:
            data = self._get_json(
                "Mod/Categories",
                {
                    "_idCategoryRow": skins_category_id,
                    "_sSort": "a_to_z",
                    "_bShowEmpty": "true",
                },
            )
            if not isinstance(data, list):
                raise GameBananaError(f"Unexpected categories payload: {type(data).__name__}")
            self._cache_write(cache_key, data)

        heroes: list[HeroCategory] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            if item.get("_bIsObsolete"):
                continue
            count = int(item.get("_nItemCount", 0))
            if count <= 0:
                continue
            heroes.append(
                HeroCategory(
                    category_id=int(item["_idRow"]),
                    name=str(item["_sName"]).strip(),
                    item_count=count,
                    url=str(item.get("_sUrl", "")),
                    icon_url=str(item.get("_sIconUrl", "")),
                )
            )
        return heroes

    def fetch_category_mods(
        self,
        category_id: int,
        hero_name: str,
        page: int = 1,
        per_page: int = 50,
        use_cache: bool = True,
    ) -> tuple[list[ModCandidate], int]:
        """Fetch one page of skin mods for a hero category."""
        cache_key = f"cat_{category_id}_p{page}_n{per_page}"
        data = self._cache_read(cache_key, INDEX_PAGE_CACHE_TTL) if use_cache else None
        if data is None:
            data = self._get_json(
                "Mod/Index",
                {
                    "_nPerpage": per_page,
                    "_aFilters[Generic_Category]": category_id,
                    "_nPage": page,
                },
            )
            if not isinstance(data, dict):
                raise GameBananaError(f"Unexpected Mod/Index payload: {type(data).__name__}")
            self._cache_write(cache_key, data)

        meta = data.get("_aMetadata") or {}
        total_records = int(meta.get("_nRecordCount", 0))
        records = data.get("_aRecords") or []
        candidates: list[ModCandidate] = []
        for rec in records:
            if not isinstance(rec, dict) or "_idRow" not in rec:
                continue
            submitter = rec.get("_aSubmitter") or {}
            visibility = str(rec.get("_sInitialVisibility", "show")).lower()
            is_nsfw = bool(rec.get("_bHasContentRatings")) or visibility not in ("show", "")
            candidates.append(
                ModCandidate(
                    mod_id=int(rec["_idRow"]),
                    name=str(rec.get("_sName", f"Mod {rec['_idRow']}")).strip(),
                    hero_name=hero_name,
                    hero_category_id=category_id,
                    profile_url=str(rec.get("_sProfileUrl", f"https://gamebanana.com/mods/{rec['_idRow']}")),
                    author=str(submitter.get("_sName", "")),
                    likes=int(rec.get("_nLikeCount", 0)),
                    views=int(rec.get("_nViewCount", 0)),
                    is_nsfw=is_nsfw,
                    is_obsolete=bool(rec.get("_bIsObsolete", False)),
                    has_files=bool(rec.get("_bHasFiles", True)),
                    thumbnail_url=_extract_thumbnail_url(rec),
                )
            )
        return candidates, total_records

    def fetch_mod_files(self, mod_id: int, use_cache: bool = True) -> list[ModFile]:
        """Fetch downloadable files for a single mod."""
        cache_key = f"mod_files_{mod_id}"
        data = self._cache_read(cache_key, FILES_CACHE_TTL) if use_cache else None
        if data is None:
            data = self._get_json(f"Mod/{mod_id}/Files")
            if not isinstance(data, list):
                raise GameBananaError(f"Unexpected Mod/{mod_id}/Files payload: {type(data).__name__}")
            self._cache_write(cache_key, data)

        files: list[ModFile] = []
        for item in data:
            if not isinstance(item, dict) or "_idRow" not in item:
                continue
            files.append(
                ModFile(
                    file_id=int(item["_idRow"]),
                    filename=str(item.get("_sFile", "")),
                    filesize=int(item.get("_nFilesize", 0)),
                    download_url=str(item.get("_sDownloadUrl", "")),
                    md5=str(item.get("_sMd5Checksum", "")),
                    av_result=str(item.get("_sAvResult", "")),
                    analysis_result=str(item.get("_sAnalysisResult", "")),
                    is_archived=bool(item.get("_bIsArchived", False)),
                    version=str(item.get("_sVersion", "")),
                )
            )
        return files
