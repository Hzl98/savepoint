"""Finds a game's save files and tells whether a play session changed them.

Each emulator has a save folder and a "save file name" pattern, e.g.
  {rom_name}.srm        RetroArch, saves in one folder
  **/{rom_name}.srm     RetroArch with "sort saves by core" turned on
  {rom_name}.sav        melonDS
Wildcards (*, ?, **) are allowed. Patterns that need values Savepoint can't
know yet (such as a PSP game ID) return None: "can't tell".
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .launch import LaunchError, expand, fill
from .models import Emulator, Game

Snapshot = dict[str, tuple[float, int]]  # path -> (modified time, size)


def save_files(game: Game, emu: Emulator) -> list[Path] | None:
    if not emu.save_dir or not emu.save_pattern:
        return None
    rom = Path(expand(game.rom_path))
    try:
        pattern = fill(emu.save_pattern, {"rom_name": rom.stem, "core": game.core})
    except LaunchError:
        return None
    base = Path(expand(emu.save_dir))
    if any(c in pattern for c in "*?["):
        if not base.is_dir():
            return []
        try:
            return sorted(p for p in base.glob(pattern) if p.is_file())
        except (OSError, ValueError):
            return None
    return [base / pattern]


def snapshot(paths: list[Path]) -> Snapshot:
    snap: Snapshot = {}
    for p in paths:
        try:
            st = p.stat()
        except OSError:
            continue
        snap[str(p)] = (st.st_mtime, st.st_size)
    return snap


@dataclass
class SaveChange:
    changed: bool
    modified: datetime | None = None
    size: int = 0
    files: tuple[str, ...] = ()


def compare(before: Snapshot, after: Snapshot) -> SaveChange:
    touched = tuple(path for path, stat in after.items() if before.get(path) != stat)
    if not touched:
        return SaveChange(False)
    newest = max(after[p][0] for p in touched)
    return SaveChange(True, datetime.fromtimestamp(newest).replace(microsecond=0),
                      sum(after[p][1] for p in after), touched)
