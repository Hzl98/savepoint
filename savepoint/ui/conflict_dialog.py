"""Asks which copy to keep when a save changed on two devices."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout

from ..models import Game, fmt_size, fmt_time
from .widgets import label

KEEP_LOCAL = "local"
KEEP_CLOUD = "cloud"


class ConflictDialog(QDialog):
    def __init__(self, game: Game, device_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Save conflict")
        self.setMinimumWidth(480)
        self.choice: str | None = None

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(12)
        v.addWidget(label("Which save do you want to keep?", "DialogTitle"))
        other = game.cloud_device or "another device"
        v.addWidget(label(
            f"{game.title} was played on this PC and on {other} since the last sync.", wrap=True))

        local = QPushButton(
            f"This PC ({device_name})\nSaved {fmt_time(game.local_save_time)}  ·  {fmt_size(game.save_size)}")
        cloud = QPushButton(
            f"Cloud copy from {other}\nSaved {fmt_time(game.cloud_save_time)}  ·  {fmt_size(game.cloud_size or game.save_size)}")
        for btn, choice in ((local, KEEP_LOCAL), (cloud, KEEP_CLOUD)):
            btn.setObjectName("Choice")
            btn.clicked.connect(lambda _=False, c=choice: self._pick(c))
            v.addWidget(btn)

        v.addWidget(label("The copy you don't pick stays in save history, so you can restore it later.",
                          "Muted", wrap=True))
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        v.addLayout(row)

    def _pick(self, choice: str) -> None:
        self.choice = choice
        self.accept()
