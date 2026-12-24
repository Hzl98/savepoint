"""Add one of your own games: pick the file, check platform and emulator."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from ..launch import placeholders
from ..library_store import DEFAULT_CORES, EXTENSIONS, new_game_id, title_from_file
from ..models import PLATFORMS, AppConfig, Game
from .widgets import label

ROM_FILTER = "Game files (" + " ".join(f"*{e}" for e in EXTENSIONS) + ");;All files (*)"


class AddGameDialog(QDialog):
    def __init__(self, cfg: AppConfig, existing: list[Game], start_dir: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add game")
        self.setMinimumWidth(560)
        self.cfg = cfg
        self.existing = existing
        self.start_dir = start_dir
        self.game: Game | None = None

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(12)
        v.addWidget(label("Add game", "DialogTitle"))

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setVerticalSpacing(10)

        self.rom = QLineEdit()
        self.rom.setPlaceholderText("Choose the game file")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QWidget()
        rh = QHBoxLayout(row)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.addWidget(self.rom, 1)
        rh.addWidget(browse)
        form.addRow("Game file", row)

        self.title = QLineEdit()
        form.addRow("Title", self.title)

        self.platform = QComboBox()
        for pid, p in PLATFORMS.items():
            self.platform.addItem(p.name, pid)
        form.addRow("Platform", self.platform)

        self.emulator = QComboBox()
        form.addRow("Emulator", self.emulator)
        self.emu_note = label("", "Muted", wrap=True)
        form.addRow("", self.emu_note)

        self.core = QLineEdit()
        self.core.setPlaceholderText("e.g. snes9x")
        form.addRow("Core", self.core)
        self.core_note = label("The core's file name without _libretro.dll, as in RetroArch's cores folder.",
                               "Muted", wrap=True)
        form.addRow("", self.core_note)
        self.form = form
        v.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = buttons.button(QDialogButtonBox.Ok)
        ok.setText("Add game")
        ok.setObjectName("Primary")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

        self.rom.editingFinished.connect(lambda: self._on_rom(self.rom.text()))
        self.platform.currentIndexChanged.connect(self._fill_emulators)
        self.emulator.currentIndexChanged.connect(self._update_core)
        self._fill_emulators()

    # ------------------------------------------------------------------
    def _browse(self) -> None:
        start = os.path.dirname(self.rom.text()) or self.start_dir
        path, _ = QFileDialog.getOpenFileName(self, "Choose game file", start, ROM_FILTER)
        if path:
            self.set_rom(path)

    def set_rom(self, path: str) -> None:
        path = os.path.normpath(path)
        self.rom.setText(path)
        self._on_rom(path)

    def _on_rom(self, path: str) -> None:
        if not path:
            return
        if not self.title.text().strip():
            self.title.setText(title_from_file(path))
        guesses = EXTENSIONS.get(Path(path).suffix.lower())
        if guesses:
            self.platform.setCurrentIndex(self.platform.findData(guesses[0]))

    def _fill_emulators(self, *_):
        pid = self.platform.currentData()
        matches = [e for e in self.cfg.emulators if pid in e.platforms]
        shown = matches or self.cfg.emulators
        self.emulator.blockSignals(True)
        self.emulator.clear()
        for e in shown:
            self.emulator.addItem(e.name, e.id)
        self.emulator.blockSignals(False)
        if not self.cfg.emulators:
            self.emu_note.setText("No emulators are set up yet. Add one in Settings → Emulators first.")
        elif not matches:
            self.emu_note.setText(f"No emulator is set up for {PLATFORMS[pid].name}, so all are listed.")
        else:
            self.emu_note.setText("")
        self.form.setRowVisible(self.emu_note, bool(self.emu_note.text()))
        self.core.clear()  # pick the default core for the new platform
        self._update_core()

    def _update_core(self, *_):
        emu = self.cfg.emulator(self.emulator.currentData() or "")
        needs = emu is not None and "core" in placeholders(emu.args)
        self.form.setRowVisible(self.core, needs)
        self.form.setRowVisible(self.core_note, needs)
        if needs and not self.core.text().strip():
            self.core.setText(DEFAULT_CORES.get(self.platform.currentData(), ""))

    def _accept(self) -> None:
        rom = self.rom.text().strip()
        if not rom or not os.path.isfile(rom):
            QMessageBox.warning(self, "Add game", "Choose a game file that exists.")
            return
        if any(os.path.normcase(g.rom_path) == os.path.normcase(rom) for g in self.existing if not g.demo):
            QMessageBox.information(self, "Add game", "That game is already in your library.")
            return
        emu = self.cfg.emulator(self.emulator.currentData() or "")
        if emu is None:
            QMessageBox.warning(self, "Add game", "Choose an emulator. You can add one in Settings → Emulators.")
            return
        core = self.core.text().strip() if "core" in placeholders(emu.args) else ""
        if "core" in placeholders(emu.args) and not core:
            QMessageBox.warning(self, "Add game", f"{emu.name} needs a core for this game.")
            return
        self.game = Game(
            id=new_game_id(),
            title=self.title.text().strip() or title_from_file(rom),
            platform=self.platform.currentData(),
            rom_path=rom,
            emulator_id=emu.id,
            core=core,
        )
        self.accept()
