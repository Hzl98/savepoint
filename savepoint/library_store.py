"""Saves your own games (not the samples) to %APPDATA%\\Savepoint\\library.json."""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict
from datetime import datetime
from enum import Enum
from pathlib import Path

from .config import config_path
from .models import Game, SaveVersion, SyncState

# Extension -> platforms it could be. The first is the guess; the Add game
# dialog lets you change it for ambiguous ones like .iso and .chd.
EXTENSIONS: dict[str, list[str]] = {
    ".sfc": ["snes"], ".smc": ["snes"],
    ".gba": ["gba"],
    ".nds": ["nds"],
    ".3ds": ["3ds"], ".cci": ["3ds"], ".cxi": ["3ds"],
    ".z64": ["n64"], ".n64": ["n64"], ".v64": ["n64"],
    ".rvz": ["gc"], ".gcm": ["gc"], ".gcz": ["gc"], ".ciso": ["gc"],
    ".cue": ["ps1"], ".bin": ["ps1"], ".m3u": ["ps1"],
    ".chd": ["ps1", "psp"],
    ".cso": ["psp"],
    ".pbp": ["psp", "ps1"],
    ".iso": ["psp", "gc", "ps1"],
    ".nsp": ["switch"], ".nsz": ["switch"], ".xci": ["switch"],
}

DEFAULT_CORES = {
    "snes": "snes9x", "gba": "mgba", "n64": "mupen64plus_next",
    "ps1": "mednafen_psx_hw", "nds": "melonds", "psp": "ppsspp",
}


def library_path() -> Path:
    return config_path().parent / "library.json"


def new_game_id() -> str:
    return uuid.uuid4().hex[:12]


def title_from_file(path: str) -> str:
    stem = Path(path).stem
    stem = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", stem)  # drop (USA), [!], (Rev 1)…
    return re.sub(r"[_\s]+", " ", stem).strip() or Path(path).stem


def _encode(o):
    if isinstance(o, datetime):
        return o.isoformat()
    if isinstance(o, Enum):
        return o.value
    raise TypeError(type(o))


def _dt(v) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


def _decode(d: dict) -> Game:
    state = SyncState(d.get("sync_state", "no_save"))
    if state == SyncState.SYNCING:  # app closed mid-sync
        state = SyncState.LOCAL_NEWER
    return Game(
        id=d["id"], title=d["title"], platform=d["platform"], rom_path=d["rom_path"],
        emulator_id=d["emulator_id"], core=d.get("core", ""), sync_state=state,
        last_played=_dt(d.get("last_played")), playtime_minutes=int(d.get("playtime_minutes", 0)),
        local_save_time=_dt(d.get("local_save_time")), cloud_save_time=_dt(d.get("cloud_save_time")),
        cloud_device=d.get("cloud_device"), save_size=int(d.get("save_size", 0)),
        cloud_size=int(d.get("cloud_size", 0)), base_hash=d.get("base_hash", ""),
        title_id=d.get("title_id", ""), favorite=bool(d.get("favorite", False)),
        versions=[SaveVersion(_dt(v["timestamp"]), v["device"], int(v["size_bytes"]), v.get("note", ""),
                              v.get("file", ""))
                  for v in d.get("versions", [])],
    )


def load_library() -> list[Game]:
    path = library_path()
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [_decode(d) for d in raw.get("games", [])]
    except (OSError, ValueError, KeyError, TypeError):
        backup = path.with_suffix(".broken.json")
        try:
            path.replace(backup)  # keep it for the user instead of overwriting it later
        except OSError:
            pass
        return []


def save_library(games: list[Game]) -> None:
    path = library_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "games": [asdict(g) for g in games if not g.demo]}
    for g in data["games"]:
        g.pop("demo", None)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=_encode, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
