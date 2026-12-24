"""Right panel: the selected game, its save status and history."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from ..models import PLATFORMS, Emulator, Game, SaveVersion, SyncState, fmt_playtime, fmt_size, fmt_time
from .widgets import CoverWidget, StatusBadge, label


def describe_state(game: Game) -> str:
    device = game.cloud_device or "another device"
    return {
        SyncState.SYNCED: "Your save is up to date on all devices.",
        SyncState.LOCAL_NEWER: "This PC has progress that hasn't been uploaded yet.",
        SyncState.CLOUD_NEWER: f"A newer save from {device} is in the cloud. It will be downloaded before you play.",
        SyncState.CONFLICT: f"This save changed here and on {device} since the last sync. You'll choose which one to keep.",
        SyncState.NO_SAVE: "No save file yet. Savepoint checks for one each time the game closes.",
        SyncState.SYNCING: "Syncing your save…",
        SyncState.ERROR: "The last sync failed. Check your storage settings, then press Sync now.",
    }[game.sync_state]


class DetailsPanel(QWidget):
    play_requested = Signal(object)
    sync_requested = Signal(object)
    restore_requested = Signal(object, object)   # Game, SaveVersion
    open_folder_requested = Signal(object)
    favorite_toggled = Signal(object)
    remove_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Details")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(340)
        self.game: Game | None = None
        self._playing = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)

        empty = label("Select a game to see its save status.", "Muted", wrap=True)
        empty.setAlignment(Qt.AlignCenter)
        self.stack.addWidget(empty)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.body = body
        scroll.setWidget(body)
        self.stack.addWidget(scroll)

        v = QVBoxLayout(body)
        v.setContentsMargins(22, 22, 22, 22)
        v.setSpacing(12)

        self.cover = CoverWidget()
        self.cover.setFixedHeight(200)
        v.addWidget(self.cover)

        title_row = QHBoxLayout()
        self.title = label("", "GameTitle", wrap=True)
        self.fav_btn = QPushButton("☆")
        self.fav_btn.setObjectName("Ghost")
        self.fav_btn.setToolTip("Favorite")
        self.fav_btn.setStyleSheet("font-size: 20px;")
        self.fav_btn.clicked.connect(lambda: self.game and self.favorite_toggled.emit(self.game))
        title_row.addWidget(self.title, 1)
        title_row.addWidget(self.fav_btn, 0, Qt.AlignTop)
        v.addLayout(title_row)

        self.subtitle = label("", "Muted", wrap=True)
        v.addWidget(self.subtitle)
        self.demo_note = label("Sample game: playing and syncing are simulated.")
        self.demo_note.setStyleSheet("color: #F5B841; background: rgba(245,184,65,0.12);"
                                     " border-radius: 8px; padding: 6px 10px;")
        self.demo_note.setWordWrap(True)
        v.addWidget(self.demo_note)

        self.play_btn = QPushButton("▶  Play")
        self.play_btn.setObjectName("Play")
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.clicked.connect(lambda: self.game and self.play_requested.emit(self.game))
        v.addSpacing(4)
        v.addWidget(self.play_btn)

        actions = QHBoxLayout()
        self.sync_btn = QPushButton("⟳  Sync now")
        self.sync_btn.clicked.connect(lambda: self.game and self.sync_requested.emit(self.game))
        self.folder_btn = QPushButton("Open save folder")
        self.folder_btn.clicked.connect(lambda: self.game and self.open_folder_requested.emit(self.game))
        actions.addWidget(self.sync_btn)
        actions.addWidget(self.folder_btn)
        v.addLayout(actions)

        v.addSpacing(6)
        v.addWidget(label("SAVE", "SectionTitle"))
        box = QFrame()
        box.setObjectName("InfoBox")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(14, 12, 14, 12)
        bv.setSpacing(10)
        self.badge = StatusBadge()
        bv.addWidget(self.badge)
        self.state_text = label("", wrap=True)
        bv.addWidget(self.state_text)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        self.rows: dict[str, object] = {}
        for i, (key, name) in enumerate([("local", "This PC"), ("cloud", "Cloud"),
                                          ("device", "Uploaded by"), ("played", "Last played"),
                                          ("playtime", "Play time")]):
            grid.addWidget(label(name, "Muted"), i, 0, Qt.AlignTop)
            value = label("")
            grid.addWidget(value, i, 1)
            self.rows[key] = value
        grid.setColumnStretch(1, 1)
        bv.addLayout(grid)
        v.addWidget(box)

        v.addSpacing(6)
        v.addWidget(label("SAVE HISTORY", "SectionTitle"))
        self.history = QListWidget()
        self.history.setObjectName("History")
        self.history.setMinimumHeight(150)
        self.history.itemSelectionChanged.connect(self._update_restore)
        v.addWidget(self.history)
        self.restore_btn = QPushButton("Restore selected version…")
        self.restore_btn.clicked.connect(self._restore)
        v.addWidget(self.restore_btn)
        self.remove_btn = QPushButton("Remove from library")
        self.remove_btn.setObjectName("Ghost")
        self.remove_btn.clicked.connect(lambda: self.game and self.remove_requested.emit(self.game))
        v.addWidget(self.remove_btn, 0, Qt.AlignLeft)
        v.addStretch(1)

    # ------------------------------------------------------------------
    def set_game(self, game: Game | None, emulator: Emulator | None, playing: bool) -> None:
        self.game = game
        self._emulator = emulator
        self._playing = playing
        if game is None:
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        self.refresh()

    def refresh(self) -> None:
        g = self.game
        if g is None:
            return
        self.cover.set_game(g)
        self.title.setText(g.title)
        self.fav_btn.setText("★" if g.favorite else "☆")
        self.fav_btn.setStyleSheet(f"font-size: 20px; color: {'#F5B841' if g.favorite else '#8A93A3'};")

        emu = self._emulator.name if self._emulator else "No emulator set"
        if self._emulator and g.core:
            emu += f" ({g.core})"
        self.subtitle.setText(f"{PLATFORMS[g.platform].name}  ·  {emu}")

        syncing = g.sync_state == SyncState.SYNCING
        if self._playing:
            self.play_btn.setText("●  Playing…")
            self.play_btn.setEnabled(False)
        elif syncing:
            self.play_btn.setText("Syncing…")
            self.play_btn.setEnabled(False)
        else:
            self.play_btn.setText("▶  Play")
            self.play_btn.setEnabled(True)
        self.sync_btn.setEnabled(not syncing and not self._playing)
        self.demo_note.setVisible(g.demo)
        self.remove_btn.setVisible(not g.demo)
        self.remove_btn.setEnabled(not self._playing)

        self.badge.set_state(g.sync_state)
        self.state_text.setText(describe_state(g))
        self.rows["local"].setText(fmt_time(g.local_save_time))
        self.rows["cloud"].setText(fmt_time(g.cloud_save_time))
        self.rows["device"].setText(g.cloud_device if g.cloud_save_time and g.cloud_device else "—")
        self.rows["played"].setText(fmt_time(g.last_played))
        self.rows["playtime"].setText(fmt_playtime(g.playtime_minutes))

        self.history.clear()
        for ver in g.versions:
            text = f"{fmt_time(ver.timestamp)}\n{ver.device} · {fmt_size(ver.size_bytes)}"
            if ver.note:
                text += f" · {ver.note}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, ver)
            self.history.addItem(item)
        if not g.versions:
            item = QListWidgetItem("No versions yet")
            item.setFlags(Qt.NoItemFlags)
            self.history.addItem(item)
        self._update_restore()
        # Wrapped labels make QScrollArea squeeze the content instead of scrolling;
        # pin the minimum height to what the content needs at this panel width.
        lay = self.body.layout()
        lay.activate()
        width = self.width() - 12
        need = lay.heightForWidth(width) if lay.hasHeightForWidth() else lay.sizeHint().height()
        self.body.setMinimumHeight(need)

    def _update_restore(self) -> None:
        item = self.history.currentItem()
        ok = (item is not None and item.isSelected() and item.data(Qt.UserRole) is not None
              and not self._playing and self.game is not None and self.game.sync_state != SyncState.SYNCING)
        self.restore_btn.setEnabled(ok)

    def _restore(self) -> None:
        item = self.history.currentItem()
        if item and self.game:
            ver: SaveVersion = item.data(Qt.UserRole)
            self.restore_requested.emit(self.game, ver)
