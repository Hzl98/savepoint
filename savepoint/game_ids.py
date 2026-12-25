"""Reads the ID that some emulators name saves by.

PSP      {game_id}   e.g. ULUS10107, read from the disc image (.iso, .cso, .pbp)
Switch   {title_id}  e.g. 0100A9400C9C2000, read from the game file (.nsp, .nsz) or its name
"""
from __future__ import annotations

import re
import struct
import zlib
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Callable

SECTOR = 2048
Reader = Callable[[int, int], bytes]  # (offset, length) -> data


class GameIdError(Exception):
    """The message is written for the user."""


def game_id(platform: str, rom: Path) -> str:
    if platform == "psp":
        return _psp_id(rom)
    if platform == "switch":
        try:
            raw = _nsp_title_id(rom)
        except (OSError, struct.error, ValueError):
            found = re.search(r"(?<![0-9A-Fa-f])01[0-9A-Fa-f]{14}(?![0-9A-Fa-f])", rom.name)
            raw = found.group() if found else ""
        title_id = parse_title_id(raw)
        if title_id is None:
            raise GameIdError(f"Couldn't find the title ID of “{rom.name}”. "
                              "Remove the game and add it again to enter its title ID.")
        return title_id
    raise GameIdError("Savepoint can only read game IDs for PSP and Switch games so far.")


def parse_title_id(text: str) -> str | None:
    """The base game's title ID, or None if `text` isn't a title ID. Updates and
    DLC have IDs of their own, but saves are always kept under the base game's."""
    if not re.fullmatch(r"01[0-9A-Fa-f]{14}", text):
        return None
    return f"{int(text, 16) & ~0x1FFF:016X}"


@lru_cache(maxsize=512)  # failures aren't cached
def _nsp_title_id(rom: Path) -> str:
    """From the parts of an .nsp/.nsz that aren't encrypted: the name of the ticket
    (it starts with the title ID), or the .cnmt.xml some tools add."""
    with rom.open("rb") as f:
        magic, count, names_size = struct.unpack("<4sII4x", f.read(16))
        if magic != b"PFS0" or count > 10_000 or names_size > 1 << 20:
            raise ValueError("not an NSP file")
        entries = list(struct.iter_unpack("<QQI4x", f.read(count * 24)))
        names = f.read(names_size)
        content = 16 + count * 24 + names_size
        files = {names[at:].split(b"\0", 1)[0].decode("utf-8"): (content + offset, size)
                 for offset, size, at in entries}
        for name in files:
            if name.endswith(".tik") and parse_title_id(name[:16]):
                return name[:16]
        for name, (offset, size) in files.items():
            if name.endswith(".cnmt.xml"):
                found = re.search(rb"<Id>\s*0x([0-9A-Fa-f]{16})\s*</Id>", _read(f, offset, min(size, 1 << 16)))
                if found:
                    return found.group(1).decode("ascii")
    raise ValueError("no title ID")


@lru_cache(maxsize=512)  # failures aren't cached
def _psp_id(rom: Path) -> str:
    try:
        with rom.open("rb") as f:
            magic = f.read(4)
            if magic == b"\0PBP":
                raw = _pbp_id(f)
            elif magic == b"CISO":
                raw = _disc_id(_cso_reader(f))
            else:
                raw = _disc_id(lambda offset, length: _read(f, offset, length))
    except OSError as exc:
        raise GameIdError(f"Couldn't open the game file: {exc}") from exc
    except (struct.error, zlib.error, ValueError, IndexError):
        raw = ""
    found = re.fullmatch(r"([A-Z]{4})-?(\d{5})", raw)
    if not found:
        raise GameIdError(f"Couldn't read the game ID from “{rom.name}”. Savepoint can read .iso, .cso and .pbp files.")
    return "".join(found.groups())


def _read(f: BinaryIO, offset: int, length: int) -> bytes:
    f.seek(offset)
    return f.read(length)


def _disc_id(read: Reader) -> str:
    """The first field of UMD_DATA.BIN in the root folder of an ISO 9660 image."""
    volume = read(16 * SECTOR, SECTOR)
    if volume[1:6] != b"CD001":
        raise ValueError("not an ISO image")
    start, size = struct.unpack_from("<I4xI", volume, 158)
    folder = read(start * SECTOR, min(size, 64 * SECTOR))
    pos = 0
    while pos < len(folder):
        length = folder[pos]
        if length == 0:  # entries don't cross sectors
            pos = (pos // SECTOR + 1) * SECTOR
            continue
        name = folder[pos + 33:pos + 33 + folder[pos + 32]]
        if name.split(b";")[0] == b"UMD_DATA.BIN":
            sector = struct.unpack_from("<I", folder, pos + 2)[0]
            return read(sector * SECTOR, 32).split(b"|")[0].decode("ascii")
        pos += length
    raise ValueError("no UMD_DATA.BIN")


def _cso_reader(f: BinaryIO) -> Reader:
    block, _version, align = struct.unpack("<IBB", _read(f, 16, 6))
    if not 0 < block <= 1 << 20:
        raise ValueError("bad block size")

    def read_block(n: int) -> bytes:
        first, following = struct.unpack("<II", _read(f, 24 + n * 4, 8))
        start, end = ((x & 0x7FFFFFFF) << align for x in (first, following))
        data = _read(f, start, end - start)
        return data[:block] if first & 0x80000000 else zlib.decompressobj(-15).decompress(data, block)

    def read(offset: int, length: int) -> bytes:
        blocks = range(offset // block, (offset + length - 1) // block + 1)
        skip = offset % block
        return b"".join(map(read_block, blocks))[skip:skip + length]

    return read


def _pbp_id(f: BinaryIO) -> str:
    """DISC_ID from the PARAM.SFO inside an EBOOT.PBP."""
    start, end = struct.unpack("<II", _read(f, 8, 8))
    sfo = _read(f, start, min(end - start, 1 << 16))
    keys, values, count = struct.unpack_from("<III", sfo, 8)
    for i in range(count):
        key, _fmt, length, _max, value = struct.unpack_from("<HHIII", sfo, 20 + i * 16)
        if sfo[keys + key:].split(b"\0", 1)[0] == b"DISC_ID":
            return sfo[values + value:values + value + length].rstrip(b"\0").decode("ascii")
    raise ValueError("no DISC_ID")
