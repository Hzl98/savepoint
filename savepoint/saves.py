"""Finds a game's save files and tells whether a play session changed them.

Each emulator has a save folder and a "save file name" pattern, e.g.
  {rom_name}.srm        RetroArch, saves in one folder
  **/{rom_name}.srm     RetroArch with "sort saves by core" turned on
  {rom_name}.sav        melonDS
  {game_id}*            PPSSPP: every folder in SAVEDATA for this game
  {title_id}            Eden: the game's folder inside the user's folder
Wildcards (*, ?, **) are allowed. A name without an extension means the save is a
folder. When a save can't be located, _locate() says why.
"""
from __future__ import annotations

import glob
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .game_ids import GameIdError, game_id
from .launch import LaunchError, expand, fill, placeholders
from .models import Emulator, Game
from .save_folder import TMP, SaveFolder, files_in
from .sync import LocalSave, SaveFile, SyncError

Snapshot = dict[str, tuple[float, int]]  # path -> (modified time, size)


def _has_wildcards(pattern: str) -> bool:
    return any(c in pattern for c in "*?[")


@dataclass(frozen=True)
class _Location:
    base: Path          # the emulator's save folder
    pattern: str        # the save file name, filled in for this game
    wildcards: bool
    is_folder: bool     # the name has no extension, so the save is a folder (or several)
    matches: tuple[Path, ...]


def save_root(save_dir: str) -> tuple[Path, str]:
    """Split a save folder like …/save/0000000000000000/*/ into the real folder and
    the rest as a pattern. Only * and ? count: a folder name may contain [ ]."""
    path = Path(expand(save_dir))
    parts = path.parts
    at = next((i for i, p in enumerate(parts) if "*" in p or "?" in p), None)
    if not at:
        return path, ""
    rest = [p if "*" in p or "?" in p else glob.escape(p) for p in parts[at:]]
    return Path(*parts[:at]), "/".join(rest) + "/"


def _locate(game: Game, emu: Emulator) -> _Location:
    """Raises SyncError, saying what the user can do about it."""
    if not emu.save_dir or not emu.save_pattern:
        raise SyncError(f"Set the save folder and save file name for {emu.name} in Settings → Emulators.")
    template = emu.save_pattern.replace("\\", "/")
    rom = Path(expand(game.rom_path))
    base, prefix = save_root(emu.save_dir)
    wildcards = bool(prefix) or _has_wildcards(template)
    # Names like "Zelda [!]" contain characters that mean something in a wildcard pattern.
    quote = glob.escape if wildcards else str
    values = {"rom_name": quote(rom.stem), "core": quote(game.core)}
    for name in {"game_id", "title_id"} & placeholders(template):
        try:
            typed = game.title_id if name == "title_id" else ""
            values[name] = typed or game_id(game.platform, rom)
        except GameIdError as exc:
            raise SyncError(str(exc)) from exc
    try:
        pattern = prefix + fill(template, values)
    except LaunchError as exc:
        raise SyncError(f"The save file name for {emu.name} isn't right. {exc}") from exc

    is_folder = not Path(template).suffix
    try:
        if wildcards:
            found = sorted(p for p in base.glob(pattern) if TMP not in p.parts and (is_folder or p.is_file())) \
                if base.is_dir() else []
        else:
            found = [base / pattern]
    except (OSError, ValueError, NotImplementedError) as exc:
        raise SyncError(f"Couldn't search {base} for saves: {exc}") from exc
    return _Location(base, pattern, wildcards, is_folder, tuple(found))


def save_files(game: Game, emu: Emulator) -> list[Path] | None:
    """Every file of the game's save, or None if Savepoint can't tell where it is."""
    try:
        loc = _locate(game, emu)
        return [f for m in loc.matches for f in files_in(m)] if loc.is_folder else list(loc.matches)
    except (SyncError, OSError):
        return None


def why_not_found(game: Game, emu: Emulator) -> str:
    """Why save_files() returned None."""
    try:
        _locate(game, emu)
    except SyncError as exc:
        return str(exc)
    return f"Couldn't read the save folder for {emu.name}."


def local_save(game: Game, emu: Emulator) -> LocalSave:
    """The save to sync. Raises SyncError if Savepoint can't tell where it is."""
    loc = _locate(game, emu)
    if not loc.is_folder:
        if len(loc.matches) > 1:
            raise _ambiguous(game, loc.matches)
        if loc.matches:
            return SaveFile(loc.matches[0], loc.matches[0].suffix)
        return SaveFile(None, Path(emu.save_pattern).suffix)

    parent, _, last = loc.pattern.rpartition("/")
    if not _has_wildcards(last):  # one folder that is the save
        if len(loc.matches) > 1:
            raise _ambiguous(game, loc.matches)
        return SaveFolder(loc.matches[0] if loc.matches else None, "*")
    # Several folders next to each other that together are the save.
    parents = sorted({m.parent for m in loc.matches})
    if len(parents) > 1:
        raise _ambiguous(game, parents)
    if parents:
        root = parents[0]
    else:
        root = loc.base / parent if not _has_wildcards(parent) else loc.base if parent == "**" else None
    return SaveFolder(root, last)


def _ambiguous(game: Game, found) -> SyncError:
    names = "\n".join(str(p) for p in found[:5])
    return SyncError(f"Found saves for {game.title} in {len(found)} places, so Savepoint can't tell which one to "
                     f"sync. Remove the extra ones, or make the save folder in Settings → Emulators more exact:\n{names}")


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
