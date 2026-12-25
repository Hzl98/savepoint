"""A save made of several files, synced as one zip.

`root` is a folder and `pattern` picks what belongs to the game in it:
  PPSSPP  root = …/SAVEDATA             pattern = ULUS10107*   (one folder per slot)
  Eden    root = …/{user}/{title_id}    pattern = *            (the whole folder)

The zip is always byte-for-byte the same for the same content (stored, sorted,
fixed dates), because sync.py recognises saves by hash. The Android client has
to build it the same way.
"""
from __future__ import annotations

import io
import os
import shutil
import zipfile
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

from .sync import LocalData, SyncError

TMP = ".savepoint-tmp"


def files_in(path: Path) -> list[Path]:
    """The path itself if it's a file, or every file below it."""
    if path.is_file():
        return [path]
    return sorted(p for p in path.rglob("*") if p.is_file() and TMP not in p.parts)


def pack(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 0
            z.writestr(info, files[name])
    return out.getvalue()


def unpack(data: bytes, pattern: str) -> dict[str, bytes]:
    """Refuses names that would end up outside this game's save."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError) as exc:
        raise SyncError("The save in storage isn't a save folder, so nothing was changed.") from exc
    for name in files:
        parts = name.split("/")
        if any(p in ("", ".", "..", TMP) or "\\" in p or ":" in p for p in parts) or not fnmatch(parts[0], pattern):
            raise SyncError(f"The save in storage contains an unexpected file ({name}), so nothing was changed.")
    if not files:
        raise SyncError("The save in storage is empty, so nothing was changed.")
    return files


class SaveFolder:
    ext = ".zip"

    def __init__(self, root: Path | None, pattern: str):
        self.root = root  # None: no save yet, and the folder it goes in isn't known
        self.pattern = pattern

    def _members(self) -> list[Path]:
        if self.root is None or not self.root.is_dir():
            return []
        return [p for p in self.root.iterdir() if p.name != TMP and fnmatch(p.name, self.pattern)]

    def read(self) -> LocalData | None:
        try:
            self._recover()
            files = [f for m in self._members() for f in files_in(m)]
            if not files:
                return None
            modified = max(f.stat().st_mtime for f in files)
            return LocalData(pack({f.relative_to(self.root).as_posix(): f.read_bytes() for f in files}), modified)
        except OSError as exc:
            raise SyncError(f"Couldn't read the save folder: {exc}") from exc

    def write(self, data: bytes, modified: float) -> None:
        """Replace the whole save. If anything fails, the old one is put back."""
        if self.root is None:
            raise SyncError("The cloud has a save, but Savepoint can't tell which folder it goes in. "
                            "Save once in the game, close it, then press Sync now.")
        files = unpack(data, self.pattern)
        tmp = self.root / TMP
        new, old = tmp / "new", tmp / "old"
        try:
            self._recover()
            for name, content in files.items():
                target = new / PurePosixPath(name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                current, when = self.root / PurePosixPath(name), modified
                if current.is_file() and current.read_bytes() == content:
                    when = current.stat().st_mtime  # unchanged files keep their date
                os.utime(target, (when, when))
            old.mkdir()
            try:
                for member in self._members():
                    os.replace(member, old / member.name)
                for member in list(new.iterdir()):
                    os.replace(member, self.root / member.name)
            except OSError:
                self._recover({name.split("/")[0] for name in files})
                raise
            os.replace(old, tmp / "done")  # from here on the new save counts
        except OSError as exc:
            raise SyncError(f"Couldn't write the save folder. Is the emulator still open?\n{exc}") from exc
        finally:
            if not old.exists():
                shutil.rmtree(tmp, ignore_errors=True)

    def _recover(self, added: set[str] = frozenset()) -> None:
        """Undo a replacement that didn't finish (error, crash or power cut)."""
        if self.root is None:
            return
        tmp = self.root / TMP
        old = tmp / "old"
        if old.is_dir():
            waiting = {p.name for p in (tmp / "new").iterdir()} if (tmp / "new").is_dir() else set()
            backups = list(old.iterdir())
            for name in (added - waiting) | {p.name for p in backups}:
                target = self.root / name
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink(missing_ok=True)
            for p in backups:
                os.replace(p, self.root / p.name)
        if tmp.exists():
            shutil.rmtree(tmp)
