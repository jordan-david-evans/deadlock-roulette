"""Pure-Python Source 2 VPK v1/v2 reader and deduplicating VPK v2 packer."""

from __future__ import annotations

import hashlib
import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

VPK_SIGNATURE = 0x55AA1234
VPK_INLINE_ARCHIVE = 0x7FFF
VPK_TERMINATOR = 0xFFFF
MAX_SINGLE_VPK_DATA_BYTES = 3_800_000_000  # stay safely under uint32 4 GiB limit


class VpkError(RuntimeError):
    """Raised on malformed or unsupported VPK archives."""


@dataclass(frozen=True)
class VpkEntry:
    """Metadata for one file inside a VPK archive."""

    path: str
    crc32: int
    preload_bytes: int
    archive_index: int
    entry_offset: int
    entry_length: int
    preload_data: bytes = b""


def _read_cstring(buf: bytes, pos: int) -> tuple[str, int]:
    end = buf.find(b"\x00", pos)
    if end == -1:
        raise VpkError("Unterminated C-string in VPK directory tree")
    return buf[pos:end].decode("utf-8", errors="replace"), end + 1


def _resolve_chunk_path(dir_vpk_path: Path, archive_index: int) -> Path:
    stem = dir_vpk_path.stem
    if stem.endswith("_dir"):
        prefix = stem[:-4]
        return dir_vpk_path.with_name(f"{prefix}_{archive_index:03d}.vpk")
    return dir_vpk_path.with_name(f"{stem}_{archive_index:03d}.vpk")


def read_vpk_entries(vpk_path: Path) -> tuple[list[VpkEntry], int]:
    """Parse a VPK v1 or v2 file and return (entries, data_section_offset)."""
    with vpk_path.open("rb") as f:
        header_base = f.read(12)
        if len(header_base) < 12:
            raise VpkError(f"{vpk_path.name}: file too small to be a VPK")
        sig, version, tree_size = struct.unpack("<III", header_base)
        if sig != VPK_SIGNATURE:
            raise VpkError(f"{vpk_path.name}: invalid VPK signature 0x{sig:08x}")
        if version == 1:
            header_size = 12
        elif version == 2:
            ext = f.read(16)
            if len(ext) < 16:
                raise VpkError(f"{vpk_path.name}: truncated VPK v2 header")
            header_size = 28
        else:
            raise VpkError(f"{vpk_path.name}: unsupported VPK version {version}")

        tree_bytes = f.read(tree_size)
        if len(tree_bytes) < tree_size:
            raise VpkError(f"{vpk_path.name}: truncated VPK directory tree")

    entries: list[VpkEntry] = []
    pos = 0
    tree_len = len(tree_bytes)

    while pos < tree_len:
        ext, pos = _read_cstring(tree_bytes, pos)
        if ext == "":
            break
        while pos < tree_len:
            directory, pos = _read_cstring(tree_bytes, pos)
            if directory == "":
                break
            while pos < tree_len:
                filename, pos = _read_cstring(tree_bytes, pos)
                if filename == "":
                    break
                if pos + 18 > tree_len:
                    raise VpkError(f"{vpk_path.name}: truncated VPK entry header")
                crc32, preload_len, archive_idx, entry_off, entry_len, term = struct.unpack(
                    "<IHHIIH", tree_bytes[pos : pos + 18]
                )
                pos += 18
                if term != VPK_TERMINATOR:
                    raise VpkError(f"{vpk_path.name}: bad VPK entry terminator 0x{term:04x}")
                if pos + preload_len > tree_len:
                    raise VpkError(f"{vpk_path.name}: truncated VPK preload bytes")
                preload = tree_bytes[pos : pos + preload_len]
                pos += preload_len

                dir_part = "" if directory == " " else directory.strip("/")
                ext_part = "" if ext == " " else f".{ext}"
                full_name = f"{filename}{ext_part}"
                full_path = f"{dir_part}/{full_name}" if dir_part else full_name
                entries.append(
                    VpkEntry(
                        path=full_path.replace("\\", "/"),
                        crc32=crc32,
                        preload_bytes=preload_len,
                        archive_index=archive_idx,
                        entry_offset=entry_off,
                        entry_length=entry_len,
                        preload_data=preload,
                    )
                )

    data_offset = header_size + tree_size
    return entries, data_offset


def read_all_vpk_files(vpk_path: Path) -> dict[str, bytes]:
    """Read every entry's raw bytes from a VPK (inline or multi-part)."""
    entries, data_offset = read_vpk_entries(vpk_path)
    result: dict[str, bytes] = {}
    open_chunks: dict[int, object] = {}

    try:
        with vpk_path.open("rb") as dir_file:
            for entry in entries:
                chunks: list[bytes] = []
                if entry.preload_data:
                    chunks.append(entry.preload_data)
                if entry.entry_length > 0:
                    if entry.archive_index == VPK_INLINE_ARCHIVE:
                        dir_file.seek(data_offset + entry.entry_offset)
                        payload = dir_file.read(entry.entry_length)
                    else:
                        fh = open_chunks.get(entry.archive_index)
                        if fh is None:
                            chunk_path = _resolve_chunk_path(vpk_path, entry.archive_index)
                            if not chunk_path.is_file():
                                raise VpkError(
                                    f"Missing VPK chunk {chunk_path.name} referenced by {vpk_path.name}"
                                )
                            fh = chunk_path.open("rb")
                            open_chunks[entry.archive_index] = fh
                        fh.seek(entry.entry_offset)
                        payload = fh.read(entry.entry_length)
                    if len(payload) != entry.entry_length:
                        raise VpkError(f"{vpk_path.name}: short read for {entry.path}")
                    chunks.append(payload)
                result[entry.path] = b"".join(chunks)
    finally:
        for fh in open_chunks.values():
            fh.close()  # type: ignore[attr-defined]

    return result


def _split_vpk_path(entry_path: str) -> tuple[str, str, str]:
    normalized = entry_path.replace("\\", "/").lstrip("/")
    if "/" in normalized:
        directory, base = normalized.rsplit("/", 1)
    else:
        directory, base = " ", normalized
    if "." in base:
        stem, ext = base.rsplit(".", 1)
    else:
        stem, ext = base, " "
    return ext, directory, stem


def pack_vpk_from_mapping(
    files: dict[str, bytes],
    output_vpk_path: Path,
) -> tuple[int, int]:
    """Pack a mapping of {vpk_path: raw_bytes} into a valid Source 2 VPK v2 file.

    Identical file blobs are deduplicated by SHA-256.
    Returns (total_entries, unique_blobs).
    """
    output_vpk_path.parent.mkdir(parents=True, exist_ok=True)

    # Group by ext -> dir -> [(stem, raw_bytes)]
    tree_map: dict[str, dict[str, list[tuple[str, bytes]]]] = {}
    for raw_path, data in sorted(files.items()):
        ext, directory, stem = _split_vpk_path(raw_path)
        tree_map.setdefault(ext, {}).setdefault(directory, []).append((stem, data))

    # Deduplicate blobs and compute offsets
    blob_offsets: dict[bytes, int] = {}
    blobs: list[bytes] = []
    current_offset = 0

    tree_parts: list[bytes] = []
    for ext, dirs in sorted(tree_map.items()):
        tree_parts.append(ext.encode("utf-8") + b"\x00")
        for directory, items in sorted(dirs.items()):
            tree_parts.append(directory.encode("utf-8") + b"\x00")
            for stem, data in items:
                digest = hashlib.sha256(data).digest()
                offset = blob_offsets.get(digest)
                if offset is None:
                    offset = current_offset
                    blob_offsets[digest] = offset
                    blobs.append(data)
                    current_offset += len(data)
                    if current_offset > MAX_SINGLE_VPK_DATA_BYTES:
                        raise VpkError(
                            "Merged VPK exceeds 3.8 GB single-file limit; reduce max_size_mb or exclude heroes."
                        )
                crc = zlib.crc32(data) & 0xFFFFFFFF
                tree_parts.append(stem.encode("utf-8") + b"\x00")
                tree_parts.append(
                    struct.pack(
                        "<IHHIIH",
                        crc,
                        0,  # preload_bytes
                        VPK_INLINE_ARCHIVE,
                        offset,
                        len(data),
                        VPK_TERMINATOR,
                    )
                )
            tree_parts.append(b"\x00")
        tree_parts.append(b"\x00")
    tree_parts.append(b"\x00")

    tree_bytes = b"".join(tree_parts)
    tree_size = len(tree_bytes)
    data_size = current_offset

    header = struct.pack(
        "<IIIIIII",
        VPK_SIGNATURE,
        2,  # version
        tree_size,
        data_size,
        0,  # archive_md5_section_size
        48,  # other_md5_section_size
        0,  # signature_section_size
    )

    tree_md5 = hashlib.md5(tree_bytes).digest()
    archive_md5_section_md5 = hashlib.md5(b"").digest()

    whole_hasher = hashlib.md5()
    whole_hasher.update(header)
    whole_hasher.update(tree_bytes)
    for blob in blobs:
        whole_hasher.update(blob)
    whole_hasher.update(tree_md5)
    whole_hasher.update(archive_md5_section_md5)
    whole_md5 = whole_hasher.digest()

    tmp_path = output_vpk_path.with_suffix(output_vpk_path.suffix + ".tmp")
    try:
        with tmp_path.open("wb") as out:
            out.write(header)
            out.write(tree_bytes)
            for blob in blobs:
                out.write(blob)
            out.write(tree_md5)
            out.write(archive_md5_section_md5)
            out.write(whole_md5)
        os.replace(tmp_path, output_vpk_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return len(files), len(blobs)
