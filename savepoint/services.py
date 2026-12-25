"""Launch and sync service.

Launching is real: the emulator is started as a child process, Savepoint
watches for it to exit, then checks whether the game's save file changed.

Syncing your own games is real too: sync.py does the work in a worker thread, one
game at a time, and this class applies the result to the Game on the UI thread.

Sample games (game.demo) simulate the whole session and its syncing, so the UI
can still be explored without emulators or storage.
"""
from __future__ import annotations

import subprocess
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

from .launch import LaunchError, build_command
from .models import AppConfig, BackendConfig, Game, SaveVersion, SyncState
from .saves import SaveChange, compare, local_save, save_files, snapshot
from .storage import StorageBackend, StorageError, create_backend
from .sync import KEEP_CLOUD, KEEP_LOCAL, PULL, RESTORE, SYNC, SyncError, SyncOutcome, SyncRequest, cloud_prefix, run_sync

UPLOAD = "upload"
DOWNLOAD = "download"

QUICK_EXIT_SECONDS = 5


@dataclass
class _Job:
    game: Game
    direction: str            # UPLOAD / DOWNLOAD (sample games), or a mode from sync.py
    then_launch: bool
    prior_state: SyncState
    ask: bool = False         # let the user choose right away if there's a conflict
    restore_file: str = ""


@dataclass
class SessionResult:
    seconds: int
    exit_code: int | None        # None for sample games
    save: SaveChange | None      # None = couldn't tell where the save is

    @property
    def quick_failure(self) -> bool:
        return self.exit_code not in (None, 0) and self.seconds < QUICK_EXIT_SECONDS


def _describe(game: Game, out: SyncOutcome) -> str:
    if out.action == "uploaded":
        return f"Uploaded save for {game.title}."
    if out.action == "downloaded":
        return f"Downloaded save for {game.title} from {out.cloud_device}."
    if out.action == "restored":
        return f"Restored an earlier save for {game.title}."
    return {
        SyncState.NO_SAVE: f"{game.title} has no save to sync yet.",
        SyncState.CONFLICT: f"{game.title} was also played on {out.cloud_device}. Press Sync now to choose a save.",
        SyncState.LOCAL_NEWER: f"{game.title} has progress to upload.",
    }.get(out.state, f"{game.title} is up to date.")


class LauncherService(QObject):
    session_started = Signal(object)          # Game
    session_ended = Signal(object, object)    # Game, SessionResult
    launch_failed = Signal(object, str)       # Game, message
    sync_started = Signal(object, str)        # Game, direction
    sync_progress = Signal(object, int)       # Game, percent
    sync_finished = Signal(object, bool, str)  # Game, ok, message
    conflict_found = Signal(object, bool)     # Game, whether it was about to launch
    launch_sync_failed = Signal(object, str)  # Game, message: launch() stopped, the user decides
    _worker_done = Signal(object, object)     # _Job, SyncOutcome or Exception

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

        self._worker: threading.Thread | None = None
        self._worker_done.connect(self._on_worker_done)
        self._store: StorageBackend | None = None
        self._closing = False

    def set_config(self, config: AppConfig) -> None:
        self.config = config
        self._store = None  # keys or bucket may have changed

    # ------------------------------------------------------------ sessions
    def launch(self, game: Game, pre_sync: str | None = None, skip_sync: bool = False) -> None:
        """Start a game. `pre_sync` is the user's choice in a conflict: UPLOAD keeps
        this PC's save, DOWNLOAD the cloud's. Otherwise your own games first check
        the cloud for a newer save, unless that's off or `skip_sync` is set."""
        if skip_sync:
            self._start_session(game)
        elif pre_sync:
            self.queue_sync(game, pre_sync, then_launch=True)
        elif not game.demo and self.config.sync_before_launch and self.can_sync(game):
            self._add_job(_Job(game, PULL, True, game.sync_state))
        else:
            self._start_session(game)

    @property
    def launch_pending(self) -> bool:
        """A game is syncing and will start after that."""
        jobs = [*self._queue, *([self._current] if self._current else [])]
        return any(j.then_launch for j in jobs)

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
        if not self.config.sync_after_close or change is None or result.quick_failure:
            return
        if game.demo:
            if change.changed:
                self.queue_sync(game, UPLOAD)
        elif self.can_sync(game):
            # Even if this session changed nothing: an earlier upload may have failed.
            self.queue_sync(game)

    # ---------------------------------------------------------------- sync
    def is_busy_with(self, game: Game) -> bool:
        return (self._current is not None and self._current.game is game) or any(
            j.game is game for j in self._queue
        )

    def can_sync(self, game: Game) -> bool:
        """Storage is set up and Savepoint knows where this game's save is."""
        emu = self.config.emulator(game.emulator_id)
        return self.config.backend.ready and emu is not None and save_files(game, emu) is not None

    def queue_sync(self, game: Game, direction: str | None = None, then_launch: bool = False,
                   ask: bool = False) -> None:
        """Your own games: no direction means "work it out"; UPLOAD / DOWNLOAD settle a conflict.
        Sample games always need a direction."""
        if not game.demo:
            direction = {UPLOAD: KEEP_LOCAL, DOWNLOAD: KEEP_CLOUD}.get(direction, SYNC)
        self._add_job(_Job(game, direction, then_launch, game.sync_state, ask))

    def restore(self, game: Game, version: SaveVersion) -> None:
        """Your own games: make an older version the current save, here and in the cloud."""
        self._add_job(_Job(game, RESTORE, False, game.sync_state, restore_file=version.file))

    def _add_job(self, job: _Job) -> None:
        if self.is_busy_with(job.game) and not job.then_launch:
            return
        self._queue.append(job)
        self._next()

    def shutdown(self, timeout: float = 15) -> None:
        """Before quitting: let the running sync finish, drop the ones still waiting."""
        self._closing = True
        self._queue.clear()
        if self._worker is not None:
            self._worker.join(timeout)
            QCoreApplication.sendPostedEvents(self)  # delivers _worker_done

    # ---- your own games
    def _start_worker(self, job: _Job) -> None:
        game, config, store = job.game, self.config, self._store
        emu = config.emulator(game.emulator_id)
        prefix, base_hash = cloud_prefix(game), game.base_hash

        def work() -> None:
            try:
                if emu is None:
                    raise SyncError("This game has no emulator. Remove it and add it again.")
                save = local_save(game, emu)
                backend = store or create_backend(config.backend)
                result = (backend, run_sync(backend, SyncRequest(
                    prefix, save, base_hash, job.direction, config.device_name,
                    config.keep_versions, job.restore_file)))
            except Exception as exc:  # anything lost here would leave the game "Syncing…" forever
                result = (None, exc)
            try:
                self._worker_done.emit(job, (config.backend, *result))
            except RuntimeError:
                pass  # the app closed meanwhile

        self._worker = threading.Thread(target=work, name="savepoint-sync", daemon=True)
        self._worker.start()

    def _on_worker_done(self, job: _Job, result: tuple[BackendConfig, StorageBackend | None, object]) -> None:
        used, store, outcome = result
        self._current = self._worker = None
        game = job.game
        if store is not None and used is self.config.backend:
            self._store = store  # reuse the connection

        if isinstance(outcome, SyncOutcome):
            self._apply(game, outcome)
            self.sync_finished.emit(game, True, _describe(game, outcome))
            if not self._closing:
                if outcome.state == SyncState.CONFLICT and (job.then_launch or job.ask):
                    self.conflict_found.emit(game, job.then_launch)
                elif job.then_launch:
                    self._start_session(game)
        else:
            message = str(outcome) if isinstance(outcome, (StorageError, SyncError)) \
                else f"Unexpected problem: {type(outcome).__name__}: {outcome}"
            game.sync_state = SyncState.CONFLICT if job.prior_state == SyncState.CONFLICT else SyncState.ERROR
            self.sync_finished.emit(game, False, message)
            if job.then_launch and not self._closing:
                self.launch_sync_failed.emit(game, message)
        if not self._closing:
            self._next()

    @staticmethod
    def _apply(game: Game, out: SyncOutcome) -> None:
        game.sync_state = out.state
        game.base_hash = out.base_hash
        game.local_save_time = out.local_time
        game.save_size = out.local_size
        game.cloud_save_time = out.cloud_time
        game.cloud_size = out.cloud_size
        game.cloud_device = out.cloud_device
        game.versions = out.versions

    # ---- queue

    def _next(self) -> None:
        if self._current is not None or not self._queue:
            return
        self._current = self._queue.popleft()
        self._progress = 0
        self._current.game.sync_state = SyncState.SYNCING
        self.sync_started.emit(self._current.game, self._current.direction)
        if self._current.game.demo:
            self._timer.start()
        else:
            self._start_worker(self._current)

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
