"""Core data types for the launcher.

These are plain dataclasses so the UI, the sync engine and the config
loader can all share them without depending on Qt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum


class SyncState(Enum):
    SYNCED = "synced"
    LOCAL_NEWER = "local_newer"
    CLOUD_NEWER = "cloud_newer"
    CONFLICT = "conflict"
    NO_SAVE = "no_save"
    SYNCING = "syncing"
    ERROR = "error"

    @property
    def label(self) -> str:
        return _SYNC_LABELS[self]

    @property
    def color(self) -> str:
        return _SYNC_COLORS[self]

    @property
    def needs_attention(self) -> bool:
        return self in (SyncState.CONFLICT, SyncState.ERROR, SyncState.LOCAL_NEWER)


_SYNC_LABELS = {
    SyncState.SYNCED: "Synced",
    SyncState.LOCAL_NEWER: "Not uploaded",
    SyncState.CLOUD_NEWER: "Cloud is newer",
    SyncState.CONFLICT: "Conflict",
    SyncState.NO_SAVE: "No save yet",
    SyncState.SYNCING: "Syncing…",
    SyncState.ERROR: "Sync failed",
}

_SYNC_COLORS = {
    SyncState.SYNCED: "#3DD68C",
    SyncState.LOCAL_NEWER: "#F5B841",
    SyncState.CLOUD_NEWER: "#5B8CFF",
    SyncState.CONFLICT: "#FF5C7A",
    SyncState.NO_SAVE: "#8A93A3",
    SyncState.SYNCING: "#5B8CFF",
    SyncState.ERROR: "#FF5C7A",
}


@dataclass(frozen=True)
class Platform:
    id: str
    name: str
    short: str
    color: str


PLATFORMS: dict[str, Platform] = {
    p.id: p
    for p in [
        Platform("snes", "Super Nintendo", "SNES", "#7B5BD6"),
        Platform("gba", "Game Boy Advance", "GBA", "#3E6FD8"),
        Platform("nds", "Nintendo DS", "NDS", "#8C96A8"),
        Platform("3ds", "Nintendo 3DS", "3DS", "#D8434F"),
        Platform("n64", "Nintendo 64", "N64", "#2E9E6A"),
        Platform("gc", "GameCube", "GC", "#5A4FCF"),
        Platform("ps1", "PlayStation", "PS1", "#6B7385"),
        Platform("ps2", "PlayStation 2", "PS2", "#6B7385"),
        Platform("ps3", "PlayStation 3", "PS3", "#6B7385"),
        Platform("psp", "PlayStation Portable", "PSP", "#3A4A6E"),
        Platform("switch", "Nintendo Switch", "Nintendo Switch", "#3A4A6E"),
    ]
}


@dataclass
class SaveVersion:
    timestamp: datetime
    device: str
    size_bytes: int
    note: str = ""
    file: str = ""  # where this version is in cloud storage; empty for sample games


@dataclass
class Emulator:
    id: str
    name: str
    executable: str
    args: str  # launch arguments; {rom} is replaced with the game file path
    save_dir: str
    save_pattern: str = "{rom_name}.srm"  # how to find a game's save file in save_dir
    platforms: list[str] = field(default_factory=list)


@dataclass
class Game:
    id: str
    title: str
    platform: str
    rom_path: str
    emulator_id: str
    core: str = ""
    sync_state: SyncState = SyncState.NO_SAVE
    last_played: datetime | None = None
    playtime_minutes: int = 0
    local_save_time: datetime | None = None
    cloud_save_time: datetime | None = None
    cloud_device: str | None = None
    save_size: int = 0
    cloud_size: int = 0
    base_hash: str = ""  # SHA-256 of the save after this device's last sync
    title_id: str = ""  # Switch: typed by the user because the game file doesn't have it
    favorite: bool = False
    versions: list[SaveVersion] = field(default_factory=list)
    demo: bool = False  # sample game: launching and syncing are simulated

    @property
    def initials(self) -> str:
        skip = {"the", "of", "a", "an", "and", "no"}
        words = [w.strip(":-'") for w in self.title.split()]
        words = [w for w in words if w and w.lower() not in skip]
        return "".join(w[0].upper() for w in words[:2]) or "?"


@dataclass
class BackendConfig:
    kind: str = "r2"  # "r2", "folder" or "webdav" (only R2 works so far)
    r2_account: str = ""  # account ID, or the full S3 API address
    r2_bucket: str = ""
    r2_access_key: str = ""
    folder_path: str = ""
    webdav_url: str = ""
    webdav_user: str = ""
    # Passwords and the R2 secret access key are never written to config.json;
    # storage/credentials.py keeps the R2 one in Windows Credential Manager.

    @property
    def ready(self) -> bool:
        """Whether there's enough here to try syncing."""
        return self.kind == "r2" and all((self.r2_account, self.r2_bucket, self.r2_access_key))

    @property
    def description(self) -> str:
        if self.kind == "r2":
            return f"Cloudflare R2 · {self.r2_bucket or 'not set'}"
        if self.kind == "webdav":
            return f"WebDAV · {self.webdav_url or 'not set'}"
        return f"Folder · {self.folder_path or 'not set'}"


@dataclass
class AppConfig:
    device_name: str = "This PC"
    emulators: list[Emulator] = field(default_factory=list)
    rom_folders: list[str] = field(default_factory=list)
    backend: BackendConfig = field(default_factory=BackendConfig)
    keep_versions: int = 10
    sync_before_launch: bool = True
    sync_after_close: bool = True
    show_samples: bool = True

    def emulator(self, emulator_id: str) -> Emulator | None:
        return next((e for e in self.emulators if e.id == emulator_id), None)


# ---------------------------------------------------------------- helpers

RECENT_DAYS = 14


def matches_filter(game: Game, key: str, now: datetime | None = None) -> bool:
    now = now or datetime.now()
    if key == "all":
        return True
    if key == "favorites":
        return game.favorite
    if key == "recent":
        return game.last_played is not None and now - game.last_played <= timedelta(days=RECENT_DAYS)
    if key == "attention":
        return game.sync_state.needs_attention
    if key.startswith("platform:"):
        return game.platform == key.split(":", 1)[1]
    return True


def fmt_time(dt: datetime | None, now: datetime | None = None) -> str:
    if dt is None:
        return "—"
    now = now or datetime.now()
    clock = dt.strftime("%H:%M")
    if dt.date() == now.date():
        return f"Today, {clock}"
    if dt.date() == (now - timedelta(days=1)).date():
        return f"Yesterday, {clock}"
    if dt.year == now.year:
        return f"{dt.strftime('%b')} {dt.day}, {clock}"
    return f"{dt.strftime('%b')} {dt.day} {dt.year}, {clock}"


def fmt_ago(dt: datetime | None, now: datetime | None = None) -> str:
    if dt is None:
        return "Never played"
    now = now or datetime.now()
    secs = (now - dt).total_seconds()
    if secs < 60:
        return "Just now"
    if secs < 3600:
        return f"{int(secs // 60)}m ago"
    if secs < 86400:
        return f"{int(secs // 3600)}h ago"
    if secs < 86400 * 30:
        return f"{int(secs // 86400)}d ago"
    return f"{dt.strftime('%b')} {dt.day}"


def fmt_playtime(minutes: int) -> str:
    if minutes <= 0:
        return "—"
    h, m = divmod(minutes, 60)
    return f"{h}h {m}m" if h else f"{m}m"


def fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"
