"""Main window: sidebar | library grid | details panel."""
from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import QModelIndex, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from ..config import load_config, save_config
from ..library_store import load_library, save_library
from ..mock_data import sample_games
from ..models import PLATFORMS, Game, SaveVersion, SyncState, fmt_playtime, fmt_time
from ..saves import save_root, why_not_found
from ..services import DOWNLOAD, UPLOAD, LauncherService, SessionResult
from .add_game_dialog import AddGameDialog
from .conflict_dialog import KEEP_LOCAL, ConflictDialog
from .details import DetailsPanel
from .library import GAME_ROLE, LibraryModel, LibraryProxy, LibraryView
from .settings_dialog import SettingsDialog
from .sidebar import Sidebar
from .widgets import label

FILTER_TITLES = {
    "all": "All games", "favorites": "Favorites",
    "recent": "Recently played", "attention": "Needs attention",
}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Savepoint")
        self.resize(1440, 900)
        self.setMinimumSize(1180, 680)

        self.config = load_config()
        self.user_games: list[Game] = load_library()
        self.samples: list[Game] = sample_games(self.config.device_name)
        self.games: list[Game] = self._all_games()
        self.service = LauncherService(self.config, self)

        self.model = LibraryModel(self.games, self)
        self.proxy = LibraryProxy(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.sort(0)

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.setCentralWidget(root)

        self.sidebar = Sidebar(self.games)
        h.addWidget(self.sidebar)
        h.addWidget(self._build_center(), 1)
        self.details = DetailsPanel()
        h.addWidget(self.details)

        self._build_status_bar()
        self._connect()

        self.sidebar.set_footer(self.config.device_name, self.config.backend.description)
        self._update_header("all")
        self._select_first()

    # ------------------------------------------------------------- layout
    def _build_center(self) -> QWidget:
        center = QWidget()
        v = QVBoxLayout(center)
        v.setContentsMargins(26, 20, 20, 0)
        v.setSpacing(14)

        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search games")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(160)
        self.search.setMaximumWidth(380)
        bar.addWidget(self.search, 1)
        self.sort = QComboBox()
        self.sort.addItem("Sort: Title", "title")
        self.sort.addItem("Sort: Last played", "last_played")
        self.sort.addItem("Sort: Platform", "platform")
        self.sort.setMinimumWidth(150)
        bar.addWidget(self.sort)
        bar.addStretch(1)
        self.add_btn = QPushButton("+  Add game")
        self.add_btn.setObjectName("Primary")
        bar.addWidget(self.add_btn)
        self.sync_all_btn = QPushButton("⟳  Sync all")
        bar.addWidget(self.sync_all_btn)
        self.settings_btn = QPushButton("⚙  Settings")
        bar.addWidget(self.settings_btn)
        v.addLayout(bar)

        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        bh = QHBoxLayout(self.banner)
        bh.setContentsMargins(16, 10, 10, 10)
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        bh.addWidget(self.banner_text, 1)
        self.end_btn = QPushButton("Simulate game closed")
        self.end_btn.setToolTip("Sample games only. Your own games end when you close the emulator.")
        bh.addWidget(self.end_btn)
        self.banner.hide()
        v.addWidget(self.banner)

        head = QHBoxLayout()
        self.header_title = label("", "GameTitle")
        self.header_count = label("", "Muted")
        head.addWidget(self.header_title)
        head.addSpacing(8)
        head.addWidget(self.header_count, 0, Qt.AlignBottom)
        head.addStretch(1)
        v.addLayout(head)

        self.view = LibraryView()
        self.view.setModel(self.proxy)
        v.addWidget(self.view, 1)

        self.empty = label("No games here yet. Use Add game to add one.", "Muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.hide()
        v.addWidget(self.empty, 1)
        return center

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.status_msg = QLabel("Ready")
        sb.addWidget(self.status_msg, 1)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(180)
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(6)
        self.progress.hide()
        sb.addPermanentWidget(self.progress)
        self.status_backend = QLabel(self.config.backend.description)
        sb.addPermanentWidget(self.status_backend)

    def _connect(self) -> None:
        self.sidebar.filter_changed.connect(self._on_filter)
        self.search.textChanged.connect(self._on_search)
        self.sort.currentIndexChanged.connect(lambda _: self.proxy.set_sort(self.sort.currentData()))
        self.view.selectionModel().currentChanged.connect(self._on_current)
        self.view.game_activated.connect(self.play)
        QShortcut(QKeySequence(Qt.Key_Return), self.view, activated=self._play_current)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        for sig in (self.proxy.rowsInserted, self.proxy.rowsRemoved, self.proxy.modelReset, self.proxy.layoutChanged):
            sig.connect(self._update_count)

        self.add_btn.clicked.connect(self.add_game)
        self.sync_all_btn.clicked.connect(self.sync_all)
        self.settings_btn.clicked.connect(self.open_settings)
        self.end_btn.clicked.connect(self.service.end_session)

        self.details.play_requested.connect(self.play)
        self.details.sync_requested.connect(self.sync_now)
        self.details.restore_requested.connect(self.restore)
        self.details.open_folder_requested.connect(self.open_save_folder)
        self.details.favorite_toggled.connect(self.toggle_favorite)
        self.details.remove_requested.connect(self.remove_game)

        s = self.service
        s.sync_started.connect(self._on_sync_started)
        s.sync_progress.connect(lambda _g, pct: self.progress.setValue(pct))
        s.sync_finished.connect(self._on_sync_finished)
        s.session_started.connect(self._on_session_started)
        s.session_ended.connect(self._on_session_ended)
        s.launch_failed.connect(self._on_launch_failed)
        s.conflict_found.connect(self._on_conflict_found)
        s.launch_sync_failed.connect(self._on_launch_sync_failed)

    # ------------------------------------------------------------ helpers
    def _all_games(self) -> list[Game]:
        return self.user_games + (self.samples if self.config.show_samples else [])

    def _reload_games(self) -> None:
        self.games = self._all_games()
        self.model.set_games(self.games)
        self.sidebar.rebuild(self.games)
        self._update_count()
        self._select_first()

    def _select_first(self) -> None:
        if self.proxy.rowCount():
            self.view.setCurrentIndex(self.proxy.index(0, 0))
        else:
            self.details.set_game(None, None, False)

    def _select(self, game: Game) -> None:
        for row in range(self.proxy.rowCount()):
            idx = self.proxy.index(row, 0)
            if idx.data(GAME_ROLE) is game:
                self.view.setCurrentIndex(idx)
                self.view.scrollTo(idx)
                return

    def _persist(self) -> None:
        try:
            save_library(self.user_games)
        except OSError as exc:
            self._say(f"Couldn't save your library: {exc}")

    def _say(self, text: str) -> None:
        self.status_msg.setText(text)

    def _refresh(self, game: Game) -> None:
        if not game.demo:
            self._persist()
        self.model.game_changed(game)
        self.sidebar.update_counts(self.games)
        if self.details.game is game:
            self.details._playing = self.service.playing is game
            self.details.refresh()

    def _update_header(self, key: str) -> None:
        if key.startswith("platform:"):
            from ..models import PLATFORMS
            title = PLATFORMS[key.split(":", 1)[1]].name
        else:
            title = FILTER_TITLES.get(key, "Games")
        self.header_title.setText(title)
        self._update_count()

    def _update_count(self, *_):
        n = self.proxy.rowCount()
        self.header_count.setText(f"{n} game{'s' if n != 1 else ''}")
        self.view.setVisible(n > 0)
        self.empty.setVisible(n == 0)

    def _play_current(self) -> None:
        idx = self.view.currentIndex()
        if idx.isValid():
            self.play(idx.data(GAME_ROLE))

    def _ask_conflict(self, game: Game) -> str | None:
        dlg = ConflictDialog(game, self.config.device_name, self)
        if dlg.exec() != ConflictDialog.Accepted:
            return None
        return UPLOAD if dlg.choice == KEEP_LOCAL else DOWNLOAD

    # ------------------------------------------------------------- events
    def _on_filter(self, key: str) -> None:
        self.proxy.set_filter(key)
        self._update_header(key)

    def _on_search(self, text: str) -> None:
        self.proxy.set_search(text)
        self._update_count()

    def _on_current(self, current: QModelIndex, _prev) -> None:
        if not current.isValid():
            return  # keep showing the last game when a filter hides it
        game: Game = current.data(GAME_ROLE)
        self.details.set_game(game, self.config.emulator(game.emulator_id), self.service.playing is game)

    # ------------------------------------------------------------ actions
    def play(self, game: Game) -> None:
        if self.service.playing is not None:
            QMessageBox.information(self, "Already playing",
                                    f"Close {self.service.playing.title} before starting another game.")
            return
        if self.service.is_busy_with(game):
            self._say(f"{game.title} is still syncing. It can start when that finishes.")
            return
        if self.service.launch_pending:
            self._say("Another game is about to start.")
            return
        emu = self.config.emulator(game.emulator_id)
        if emu is None:
            QMessageBox.warning(self, "No emulator", "Choose an emulator for this game in Settings → Emulators.")
            return

        pre: str | None = None
        if game.sync_state == SyncState.CONFLICT:
            pre = self._ask_conflict(game)
            if pre is None:
                return
        elif game.demo and game.sync_state == SyncState.CLOUD_NEWER and self.config.sync_before_launch:
            pre = DOWNLOAD
        self.service.launch(game, pre)

    def sync_now(self, game: Game) -> None:
        state = game.sync_state
        if state == SyncState.CONFLICT:
            direction = self._ask_conflict(game)
            if direction:
                self.service.queue_sync(game, direction)
        elif not game.demo:
            if not self.config.backend.ready:
                self._say("Storage isn't connected yet. Set it up in Settings → Storage & sync.")
            elif not self.service.can_sync(game):
                self._say(self._no_save_location(game))
            else:
                self.service.queue_sync(game, ask=True)
        elif state == SyncState.CLOUD_NEWER:
            self.service.queue_sync(game, DOWNLOAD)
        elif state in (SyncState.LOCAL_NEWER, SyncState.ERROR):
            self.service.queue_sync(game, UPLOAD)
        elif state == SyncState.NO_SAVE:
            self._say(f"{game.title} has no save to sync yet.")
        else:
            self._say(f"{game.title} is already up to date.")

    def sync_all(self) -> None:
        queued = conflicts = skipped = 0
        ready = self.config.backend.ready
        for g in self.games:
            if g is self.service.playing:
                continue
            if g.sync_state == SyncState.CONFLICT:
                conflicts += 1
            elif not g.demo:
                if ready and self.service.can_sync(g):
                    self.service.queue_sync(g)
                    queued += 1
                else:
                    skipped += 1
            elif g.sync_state in (SyncState.LOCAL_NEWER, SyncState.ERROR):
                self.service.queue_sync(g, UPLOAD)
                queued += 1
            elif g.sync_state == SyncState.CLOUD_NEWER:
                self.service.queue_sync(g, DOWNLOAD)
                queued += 1
        if queued:
            msg = f"Syncing {queued} game{'s' if queued != 1 else ''}."
        else:
            msg = "Nothing to sync." if skipped else "Everything is up to date."
        if conflicts:
            msg += f" {conflicts} conflict{'s' if conflicts != 1 else ''} need{'s' if conflicts == 1 else ''} your choice."
        if skipped and not ready:
            msg += " Set up storage in Settings to sync your games."
        elif skipped:
            msg += f" Skipped {skipped}: press Sync now on {'it' if skipped == 1 else 'each'} to see why."
        self._say(msg)

    def restore(self, game: Game, version: SaveVersion) -> None:
        answer = QMessageBox.question(
            self, "Restore save",
            f"Restore the {game.title} save from {fmt_time(version.timestamp)} ({version.device})?\n\n"
            "Your current save will stay in history, and the restored one will be uploaded to your other devices.")
        if answer != QMessageBox.Yes:
            return
        if not game.demo:
            self.service.restore(game, version)
            return
        game.local_save_time = datetime.now().replace(microsecond=0)
        game.sync_state = SyncState.LOCAL_NEWER
        self._refresh(game)
        self.service.queue_sync(game, UPLOAD)

    def open_save_folder(self, game: Game) -> None:
        emu = self.config.emulator(game.emulator_id)
        path = str(save_root(emu.save_dir)[0]) if emu and emu.save_dir else ""
        if path and os.path.isdir(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:
            QMessageBox.information(self, "Folder not found",
                                    f"Couldn't find the save folder:\n{path or '(not set)'}\n\nCheck it in Settings → Emulators.")

    def toggle_favorite(self, game: Game) -> None:
        game.favorite = not game.favorite
        self._refresh(game)

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.config, self)
        if dlg.exec() != SettingsDialog.Accepted:
            return
        samples_changed = dlg.result_config.show_samples != self.config.show_samples
        self.config = dlg.result_config
        self.service.set_config(self.config)
        try:
            save_config(self.config)
            self._say("Settings saved.")
        except OSError as exc:
            QMessageBox.warning(self, "Couldn't save settings", str(exc))
        self.sidebar.set_footer(self.config.device_name, self.config.backend.description)
        self.status_backend.setText(self.config.backend.description)
        if samples_changed and self.service.playing is None:
            self._reload_games()
        elif self.details.game:
            g = self.details.game
            self.details.set_game(g, self.config.emulator(g.emulator_id), self.service.playing is g)

    # ----------------------------------------------------- service events
    def _on_sync_started(self, game: Game, direction: str) -> None:
        verb = {UPLOAD: "Uploading", DOWNLOAD: "Downloading"}.get(direction, "Syncing")
        self._say(f"{verb} save for {game.title}…")
        # Saves are small, so real syncs show a busy bar instead of a percentage.
        self.progress.setRange(0, 100 if game.demo else 0)
        self.progress.setValue(0)
        self.progress.show()
        self._refresh(game)

    def _on_sync_finished(self, game: Game, ok: bool, message: str) -> None:
        self.progress.hide()
        self._say(message)
        self._refresh(game)

    def _on_session_started(self, game: Game) -> None:
        emu = self.config.emulator(game.emulator_id)
        name = emu.name if emu else "the emulator"
        if game.demo:
            tail = "Your save will upload when you close the game." if self.config.sync_after_close \
                else "Automatic upload is off."
        elif self.config.sync_after_close and self.service.can_sync(game):
            tail = f"Your save will upload when you close {name}."
        else:
            tail = f"Savepoint will check your save when you close {name}."
        self.banner_text.setText(
            f"<b style='color:#7AA2FF'>●</b>&nbsp; Now playing <b>{game.title}</b> in {name}. {tail}")
        self.end_btn.setVisible(game.demo)
        self.banner.show()
        self._say(f"Started {game.title}")
        self._refresh(game)

    def _on_session_ended(self, game: Game, result: SessionResult) -> None:
        self.banner.hide()
        self._refresh(game)
        if result.quick_failure:
            QMessageBox.warning(
                self, "Emulator closed right away",
                f"{game.title} closed {result.seconds}s after starting (exit code {result.exit_code}).\n\n"
                "This usually means a wrong launch argument or a missing core. "
                "Check the emulator in Settings → Emulators.")
            self._say(f"{game.title} closed right away (exit code {result.exit_code}).")
            return
        played = fmt_playtime(round(result.seconds / 60)) if result.seconds >= 60 else "under a minute"
        if result.save is None:
            save = self._no_save_location(game)
        elif result.save.changed:
            save = "Save updated."
            if not self.config.backend.ready and not game.demo:
                save += " It stays on this PC until storage is connected."
        else:
            save = "No save changes."
        self._say(f"{game.title} closed after {played}. {save}")

    def _on_launch_failed(self, game: Game, message: str) -> None:
        QMessageBox.warning(self, f"Couldn't start {game.title}", message)
        self._say(f"Couldn't start {game.title}.")

    def _no_save_location(self, game: Game) -> str:
        emu = self.config.emulator(game.emulator_id)
        return f"Couldn't check the save. {why_not_found(game, emu) if emu else 'This game has no emulator.'}"

    def _on_conflict_found(self, game: Game, launching: bool) -> None:
        choice = self._ask_conflict(game)
        if choice is None:
            return
        if launching:
            self.service.launch(game, choice)
        else:
            self.service.queue_sync(game, choice)

    def _on_launch_sync_failed(self, game: Game, message: str) -> None:
        answer = QMessageBox.question(
            self, "Couldn't check for a newer save",
            f"{message}\n\nPlay {game.title} with the save on this PC? If another device has a newer one, "
            "you'll choose which to keep at the next sync.")
        if answer == QMessageBox.Yes:
            self.service.launch(game, skip_sync=True)

    # -------------------------------------------------------- your games
    def add_game(self) -> None:
        start = self.config.rom_folders[0] if self.config.rom_folders else ""
        dlg = AddGameDialog(self.config, self.games, start, self)
        if dlg.exec() != AddGameDialog.Accepted or dlg.game is None:
            return
        game = dlg.game
        self.user_games.append(game)
        self.games.append(game)
        self.model.add_game(game)
        self.sidebar.rebuild(self.games)
        self._persist()
        self.search.clear()
        self._select(game)
        self._say(f"Added {game.title} ({PLATFORMS[game.platform].name}).")

    def remove_game(self, game: Game) -> None:
        if game.demo or self.service.playing is game:
            return
        if self.service.is_busy_with(game):
            self._say(f"{game.title} is still syncing. You can remove it when that finishes.")
            return
        answer = QMessageBox.question(
            self, "Remove game",
            f"Remove {game.title} from your library?\n\nThe game file and its saves (here and in the cloud) aren't deleted.")
        if answer != QMessageBox.Yes:
            return
        self.user_games.remove(game)
        self.games.remove(game)
        self.model.remove_game(game)
        self.sidebar.rebuild(self.games)
        self._persist()
        self._select_first()
        self._say(f"Removed {game.title} from your library.")

    def closeEvent(self, event) -> None:
        if self.service.has_running_process:
            answer = QMessageBox.question(
                self, "A game is still running",
                f"{self.service.playing.title} is still running. If you quit now, Savepoint won't "
                "check its save when the game closes.\n\nQuit anyway?")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
        self.hide()
        self.service.shutdown()  # finish an upload that's under way
        event.accept()
