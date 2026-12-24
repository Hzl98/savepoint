"""Launch and sync service.

Launching is real: the emulator is started as a child process, Savepoint
watches for it to exit, then checks whether the game's save file changed.

Syncing is still simulated, and only for the sample games. Your own games
keep the state "Not uploaded" until a storage backend (R2) is connected.

Sample games (game.demo) simulate the whole session, so the UI can still be
explored without emulators installed.
"""
from __future__ import annotations

import subprocess
from collections import deque
from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import QObject, QTimer, Signal

from .launch import LaunchError, build_command
from .models import AppConfig, Game, SaveVersion, SyncState
from .saves import SaveChange, compare, save_files, snapshot

UPLOAD = "upload"
DOWNLOAD = "download"

QUICK_EXIT_SECONDS = 5


@dataclass
class _Job:
    game: Game
    direction: str
    then_launch: bool
    prior_state: SyncState


@dataclass
class SessionResult:
    seconds: int
    exit_code: int | None        # None for sample games
    save: SaveChange | None      # None = couldn't tell where the save is

    @property
    def quick_failure(self) -> bool:
        return self.exit_code not in (None, 0) and self.seconds < QUICK_EXIT_SECONDS


class LauncherService(QObject):
    session_started = Signal(object)          # Game
    session_ended = Signal(object, object)    # Game, SessionResult
    launch_failed = Signal(object, str)       # Game, message
    sync_started = Signal(object, str)        # Game, direction
    sync_progress = Signal(object, int)       # Game, percent
    sync_finished = Signal(object, bool, str)  # Game, ok, message

    def __init__(self, config: AppConfig, parent: QObject | None = None):
        super().__init__(parent)
        self.config = config
        self.playing: Game | None = None
        self._session_start: datetime | None = None
        self._proc: subprocess.Popen | None = None
        self._save_before: dict | None = None

        self._watch = QTimer(self)
        self._watch.setInterval(500)
        self._watch.timeout.connect(self._check_process)

        self._queue: deque[_Job] = deque()
        self._current: _Job | None = None
        self._progress = 0
        self._timer = QTimer(self)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------ sessions
    def launch(self, game: Game, pre_sync: str | None = None) -> None:
        if pre_sync and game.demo:
            self.queue_sync(game, pre_sync, then_launch=True)
        else:
            self._start_session(game)

    def _start_session(self, game: Game) -> None:
        if game.demo:
            self.playing = game
            self._session_start = datetime.now()
            self.session_started.emit(game)
            return

        emu = self.config.emulator(game.emulator_id)
        if emu is None:
            self.launch_failed.emit(game, "This game has no emulator. Remove it and add it again.")
            return
        try:
            command, cwd = build_command(emu, game)
        except LaunchError as exc:
            self.launch_failed.emit(game, str(exc))
            return

        files = save_files(game, emu)
        self._save_before = snapshot(files) if files is not None else None
        try:
            self._proc = subprocess.Popen(command, cwd=cwd)
        except OSError as exc:
            self.launch_failed.emit(game, f"Windows couldn't start {emu.name}:\n{exc}")
            return

        self.playing = game
        self._session_start = datetime.now()
        self.session_started.emit(game)
        self._watch.start()

    def _check_process(self) -> None:
        if self._proc is None or self._proc.poll() is None:
            return
        self._watch.stop()
        code = self._proc.returncode
        self._proc = None
        self._finish_session(exit_code=code)

    def end_session(self) -> None:
        """Sample games only: stands in for the emulator closing."""
        if self.playing is not None and self.playing.demo:
            self._finish_session(exit_code=None)

    @property
    def has_running_process(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _finish_session(self, exit_code: int | None) -> None:
        game = self.playing
        now = datetime.now().replace(microsecond=0)
        seconds = int((now - self._session_start).total_seconds())
        self.playing = None
        self._session_start = None

        game.last_played = now
        game.playtime_minutes += round(seconds / 60)

        if game.demo:
            game.playtime_minutes = max(game.playtime_minutes, 1)
            change: SaveChange | None = SaveChange(True, now, game.save_size or 8192)
        else:
            emu = self.config.emulator(game.emulator_id)
            files = save_files(game, emu) if emu else None
            if files is None or self._save_before is None:
                change = None
            else:
                change = compare(self._save_before, snapshot(files))
        self._save_before = None

        if change is not None and change.changed:
            game.local_save_time = change.modified
            game.save_size = change.size
            game.sync_state = SyncState.LOCAL_NEWER

        result = SessionResult(seconds, exit_code, change)
        self.session_ended.emit(game, result)
        # Only sample games "upload" for now; real uploads arrive with the R2 backend.
        if game.demo and change is not None and change.changed and self.config.sync_after_close:
            self.queue_sync(game, UPLOAD)

    # ---------------------------------------------------------------- sync
    def is_busy_with(self, game: Game) -> bool:
        return (self._current is not None and self._current.game is game) or any(
            j.game is game for j in self._queue
        )

    def queue_sync(self, game: Game, direction: str, then_launch: bool = False) -> None:
        if not game.demo:
            # No storage backend yet: leave the save marked "Not uploaded".
            self.sync_finished.emit(game, False, "Storage isn't connected yet, so the save stays on this PC.")
            if then_launch:
                self._start_session(game)
            return
        if self.is_busy_with(game) and not then_launch:
            return
        self._queue.append(_Job(game, direction, then_launch, game.sync_state))
        self._next()

    def _next(self) -> None:
        if self._current is not None or not self._queue:
            return
        self._current = self._queue.popleft()
        self._progress = 0
        self._current.game.sync_state = SyncState.SYNCING
        self.sync_started.emit(self._current.game, self._current.direction)
        self._timer.start()

    def _tick(self) -> None:
        self._progress = min(100, self._progress + 8)
        self.sync_progress.emit(self._current.game, self._progress)
        if self._progress >= 100:
            self._timer.stop()
            self._finish()

    def _finish(self) -> None:
        job, self._current = self._current, None
        game = job.game
        if job.direction == UPLOAD:
            stamp = game.local_save_time or datetime.now().replace(microsecond=0)
            game.cloud_save_time = stamp
            game.cloud_device = self.config.device_name
            game.versions.insert(0, SaveVersion(stamp, self.config.device_name, game.save_size))
            message = f"Uploaded save for {game.title} (simulated)"
        else:
            if job.prior_state == SyncState.CONFLICT and game.local_save_time:
                game.versions.insert(
                    0,
                    SaveVersion(game.local_save_time, self.config.device_name, game.save_size,
                                note="replaced by cloud copy"),
                )
            game.local_save_time = game.cloud_save_time
            message = f"Downloaded save for {game.title} from {game.cloud_device} (simulated)"
        game.versions.sort(key=lambda v: v.timestamp, reverse=True)
        del game.versions[self.config.keep_versions:]
        game.sync_state = SyncState.SYNCED
        self.sync_finished.emit(game, True, message)
        if job.then_launch:
            self._start_session(game)
        self._next()
