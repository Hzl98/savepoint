"""Decides what to do with a game's save and does it. No Qt; runs in a worker thread.

What each game has in storage:
  saves/{platform}/{game}/manifest.json     list of versions, newest first; the first is current
  saves/{platform}/{game}/history/...       the content of every version, never overwritten
  saves/{platform}/{game}/current.<ext>     copy of the current version, for people browsing the bucket

The manifest is the source of truth. Content is written before the manifest, and
the manifest is only replaced if no other device replaced it since we read it, so
an interrupted or simultaneous sync can't lose or mix up saves.

Which side changed is worked out from content hashes, not clocks: `base_hash` is
the save this device had after its last sync.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from .models import Game, SaveVersion, SyncState
from .storage.base import NotFound, PreconditionFailed, StorageBackend, StorageError

# Modes
PULL = "pull"                # before a game starts: download only
SYNC = "sync"                # upload or download, whichever is needed
KEEP_LOCAL = "keep_local"    # the user picked a side in a conflict
KEEP_CLOUD = "keep_cloud"
RESTORE = "restore"          # make an older version current

MANIFEST_VERSION = 1
ATTEMPTS = 3


class SyncError(Exception):
    """A problem on this PC. The message is written for the user."""


# ------------------------------------------------------------- local saves
@dataclass(frozen=True)
class LocalData:
    data: bytes
    modified: float

    @property
    def hash(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


class LocalSave(Protocol):
    """A save on this PC as one blob. Saves made of several files can implement this too."""
    ext: str

    def read(self) -> LocalData | None: ...
    def write(self, data: bytes, modified: float) -> None: ...


class SaveFile:
    """A save that is a single file. `path` is None when there's no save yet and
    the pattern (e.g. **/{rom_name}.srm) doesn't say where it would go."""

    def __init__(self, path: Path | None, ext: str):
        self.path = path
        self.ext = ext

    def read(self) -> LocalData | None:
        if self.path is None:
            return None
        try:
            modified = self.path.stat().st_mtime
            data = self.path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise SyncError(f"Couldn't read the save file: {exc}") from exc
        return LocalData(data, modified) if data else None  # an empty file isn't a save

    def write(self, data: bytes, modified: float) -> None:
        if self.path is None:
            raise SyncError("The cloud has a save, but Savepoint can't tell which folder it goes in. "
                            "Save once in the game, close it, then press Sync now.")
        tmp = self.path.with_name(self.path.name + ".savepoint-tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(data)
            os.utime(tmp, (modified, modified))
            os.replace(tmp, self.path)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise SyncError(f"Couldn't write the save file: {exc}") from exc


# ---------------------------------------------------------------- manifest
@dataclass(frozen=True)
class Version:
    file: str        # relative to the game's folder in storage
    hash: str
    size: int
    modified: str    # UTC, ISO 8601
    device: str
    note: str = ""

    @property
    def timestamp(self) -> float:
        return datetime.fromisoformat(self.modified).timestamp()


def _utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def _local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts).replace(microsecond=0)


def _encode(versions: list[Version]) -> bytes:
    return json.dumps({"version": MANIFEST_VERSION, "versions": [asdict(v) for v in versions]},
                      indent=2, ensure_ascii=False).encode("utf-8")


def _decode(raw: bytes) -> list[Version]:
    try:
        data = json.loads(raw)
        number = int(data["version"])
        if number <= MANIFEST_VERSION:
            versions = [Version(v["file"], v["hash"], int(v["size"]), v["modified"], v["device"], v.get("note", ""))
                        for v in data["versions"]]
            for v in versions:
                _ = v.timestamp  # reject bad dates here, not halfway through a sync
            return versions
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise StorageError("This game's manifest.json in storage is damaged, so nothing was changed.") from exc
    raise StorageError("This save was uploaded by a newer version of Savepoint. Update Savepoint on this PC.")


def cloud_prefix(game: Game) -> str:
    """The game's folder in storage. It has to be the same on every device, so it
    comes from the game's file name (Game.id is random, titles can be edited)."""
    stem = unicodedata.normalize("NFC", re.split(r"[\\/]", game.rom_path.strip())[-1])
    stem = stem.rsplit(".", 1)[0] if "." in stem.lstrip(".") else stem
    stem = re.sub(r'[\x00-\x1f\\/:*?"<>|]', "_", stem).strip()
    return f"saves/{game.platform}/{stem}/"


# -------------------------------------------------------------------- sync
@dataclass(frozen=True)
class SyncRequest:
    prefix: str
    save: LocalSave
    base_hash: str
    mode: str
    device: str
    keep_versions: int       # previous versions, not counting the current one
    restore_file: str = ""   # RESTORE: Version.file


@dataclass
class SyncOutcome:
    state: SyncState
    base_hash: str
    action: str = ""         # "uploaded", "downloaded", "restored" or "" (nothing moved)
    local_time: datetime | None = None
    local_size: int = 0
    cloud_time: datetime | None = None
    cloud_size: int = 0
    cloud_device: str | None = None
    versions: list[SaveVersion] = field(default_factory=list)


def run_sync(store: StorageBackend, req: SyncRequest) -> SyncOutcome:
    """Raises StorageError or SyncError."""
    started = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for attempt in range(ATTEMPTS):
        try:
            return _Sync(store, req, started).run()
        except (PreconditionFailed, NotFound):
            # Another device synced this game meanwhile: look again and decide again.
            if attempt == ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")


class _Sync:
    def __init__(self, store: StorageBackend, req: SyncRequest, started: str):
        self.store = store
        self.req = req
        self.started = started
        self.local = req.save.read()
        self.etag: str | None = None
        self.versions: list[Version] = []
        try:
            raw, self.etag = store.get(req.prefix + "manifest.json")
            self.versions = _decode(raw)
        except NotFound:
            pass

    def run(self) -> SyncOutcome:
        mode = self.req.mode
        state = self._compare()
        if mode == RESTORE:
            return self._restore()
        if state == SyncState.CONFLICT and mode == KEEP_LOCAL:
            return self._upload()
        if state == SyncState.CONFLICT and mode == KEEP_CLOUD:
            return self._download(self.versions[0], "downloaded")
        if state == SyncState.LOCAL_NEWER and mode != PULL:
            return self._upload()
        if state == SyncState.CLOUD_NEWER:
            return self._download(self.versions[0], "downloaded")
        if state == SyncState.SYNCED:
            return self._outcome(state, self.local.hash)
        return self._outcome(state, self.req.base_hash)

    def _compare(self) -> SyncState:
        local = self.local.hash if self.local else None
        cloud = self.versions[0].hash if self.versions else None
        if cloud is None:
            return SyncState.LOCAL_NEWER if local else SyncState.NO_SAVE
        if local == cloud:
            return SyncState.SYNCED
        if local is None or local == self.req.base_hash:
            return SyncState.CLOUD_NEWER
        if cloud == self.req.base_hash:
            return SyncState.LOCAL_NEWER
        return SyncState.CONFLICT

    # ---- actions
    def _upload(self) -> SyncOutcome:
        self._commit([self._store_local(), *self.versions], self.local.data)
        return self._outcome(SyncState.SYNCED, self.local.hash, "uploaded")

    def _restore(self) -> SyncOutcome:
        version = next((v for v in self.versions if v.file == self.req.restore_file), None)
        if version is None:
            raise SyncError("That version is no longer in the cloud. Press Sync now to update the list.")
        return self._download(version, "restored")

    def _download(self, version: Version, action: str) -> SyncOutcome:
        """Put `version` on this PC, and make it current if it isn't."""
        data, _ = self.store.get(self.req.prefix + version.file)
        if hashlib.sha256(data).hexdigest() != version.hash:
            raise StorageError("The save in storage is damaged, so your save on this PC wasn't changed.")
        versions = [version, *(v for v in self.versions if v.file != version.file)]
        # Never overwrite a save that isn't in history.
        if self.local and all(v.hash != self.local.hash for v in versions):
            versions.insert(1, replace(self._store_local(), note="replaced on this device"))
        if versions != self.versions:
            self._commit(versions, data)
        self.req.save.write(data, version.timestamp)
        self.local = LocalData(data, version.timestamp)
        return self._outcome(SyncState.SYNCED, version.hash, action)

    # ---- storage
    def _store_local(self) -> Version:
        save = self.local
        file = f"history/{self.started}-{save.hash[:8]}{self.req.save.ext}"
        self.store.put(self.req.prefix + file, save.data)
        return Version(file, save.hash, len(save.data), _utc(save.modified), self.req.device)

    def _commit(self, versions: list[Version], current: bytes) -> None:
        keep = versions[:self.req.keep_versions + 1]
        prefix = self.req.prefix
        self.store.put(prefix + "manifest.json", _encode(keep), if_match=self.etag, if_absent=self.etag is None)
        self.versions = keep
        # The sync has happened now; tidying up may fail without harm.
        try:
            self.store.put(f"{prefix}current{self.req.save.ext}", current)
            kept = {v.file for v in keep}
            for v in versions:
                if v.file not in kept:
                    self.store.delete(prefix + v.file)
        except StorageError:
            pass

    def _outcome(self, state: SyncState, base_hash: str, action: str = "") -> SyncOutcome:
        out = SyncOutcome(state, base_hash, action)
        if self.local:
            out.local_time = _local(self.local.modified)
            out.local_size = len(self.local.data)
        if self.versions:
            cur = self.versions[0]
            out.cloud_time, out.cloud_size, out.cloud_device = _local(cur.timestamp), cur.size, cur.device
        out.versions = [SaveVersion(_local(v.timestamp), v.device, v.size, "current" if i == 0 else v.note, v.file)
                        for i, v in enumerate(self.versions)]
        return out
