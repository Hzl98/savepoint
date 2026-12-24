"""Builds the command that starts an emulator with a game.

Launch arguments are a template. These placeholders are filled in:
  {rom}       full path to the game file
  {rom_name}  file name without extension
  {rom_dir}   folder that holds the game file
  {core}      the game's libretro core (RetroArch)
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path

from .models import Emulator, Game

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


class LaunchError(Exception):
    """A problem the user can fix (missing file, bad setting)."""


def expand(path: str) -> str:
    """Expand %APPDATA%-style variables and ~ in a path from settings."""
    return os.path.expanduser(os.path.expandvars(path.strip())) if path else ""


def fill(template: str, values: dict[str, str]) -> str:
    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key not in values:
            raise LaunchError(f"Unknown placeholder {{{key}}} in “{template}”.")
        return values[key]

    return _PLACEHOLDER.sub(sub, template)


def placeholders(template: str) -> set[str]:
    return set(_PLACEHOLDER.findall(template or ""))


def build_command(emu: Emulator, game: Game, windows: bool | None = None) -> tuple[str | list[str], str]:
    """Return (command, working folder). Raises LaunchError with a readable message.

    On Windows the command is one command-line string, passed to CreateProcess
    as-is, so quotes in the template behave exactly as typed. Elsewhere it's an
    argument list split shell-style.
    """
    windows = os.name == "nt" if windows is None else windows

    exe = expand(emu.executable)
    if not exe:
        raise LaunchError(f"No program is set for {emu.name}. Choose one in Settings → Emulators.")
    if not Path(exe).is_file():
        raise LaunchError(f"Can't find {emu.name} at:\n{exe}\n\nCheck the program path in Settings → Emulators.")

    rom = Path(expand(game.rom_path))
    if not rom.is_file():
        raise LaunchError(f"Can't find the game file:\n{rom}\n\nIt may have been moved or renamed.")

    if "core" in placeholders(emu.args) and not game.core:
        raise LaunchError(f"{emu.name} needs a core for {game.title}, but none is set.")

    values = {"rom": str(rom), "rom_name": rom.stem, "rom_dir": str(rom.parent), "core": game.core}
    args = fill(emu.args or "", values).strip()
    cwd = str(Path(exe).parent)  # RetroArch resolves cores\... relative to its own folder

    if windows:
        command = subprocess.list2cmdline([exe]) + (f" {args}" if args else "")
        return command, cwd
    return [exe, *shlex.split(args)], cwd
