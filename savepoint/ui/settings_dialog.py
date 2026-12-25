"""Settings: emulators, ROM folders and the storage backend."""
from __future__ import annotations

import copy
import re
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
    QTabWidget, QVBoxLayout, QWidget,
)

from ..models import PLATFORMS, AppConfig, BackendConfig, Emulator
from ..storage import StorageError, create_backend
from ..storage.credentials import load_secret, save_secret
from .widgets import label


def _path_row(edit: QLineEdit, pick_dir: bool, parent: QWidget) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.addWidget(edit, 1)
    btn = QPushButton("Browse…")

    def browse() -> None:
        if pick_dir:
            path = QFileDialog.getExistingDirectory(parent, "Choose folder", edit.text())
        else:
            path, _ = QFileDialog.getOpenFileName(parent, "Choose program", edit.text(), "Programs (*.exe);;All files (*)")
        if path:
            edit.setText(path.replace("/", "\\"))

    btn.clicked.connect(browse)
    h.addWidget(btn)
    return w


class EmulatorsTab(QWidget):
    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._loading = False

        h = QHBoxLayout(self)
        h.setContentsMargins(16, 16, 16, 16)
        h.setSpacing(16)

        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setObjectName("Plain")
        self.list.setFixedWidth(180)
        left.addWidget(self.list, 1)
        btns = QHBoxLayout()
        add = QPushButton("Add")
        add.clicked.connect(self._add)
        self.remove = QPushButton("Remove")
        self.remove.clicked.connect(self._remove)
        btns.addWidget(add)
        btns.addWidget(self.remove)
        left.addLayout(btns)
        h.addLayout(left)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setVerticalSpacing(10)
        self.name = QLineEdit()
        self.exe = QLineEdit()
        self.args = QLineEdit()
        self.save_dir = QLineEdit()
        self.pattern = QLineEdit()
        self.platforms = QListWidget()
        self.platforms.setObjectName("Plain")
        self.platforms.setMaximumHeight(130)
        for pid, p in PLATFORMS.items():
            item = QListWidgetItem(p.name)
            item.setData(Qt.UserRole, pid)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self.platforms.addItem(item)

        form.addRow("Name", self.name)
        form.addRow("Program", _path_row(self.exe, False, self))
        form.addRow("Launch arguments", self.args)
        form.addRow("", label('Use {rom} for the game file. RetroArch can use {core}, '
                              'e.g.  -L cores\\{core}_libretro.dll "{rom}"', "Muted", wrap=True))
        form.addRow("Save folder", _path_row(self.save_dir, True, self))
        form.addRow("Save file name", self.pattern)
        form.addRow("", label("How to find a game's save in that folder, e.g. {rom_name}.srm. "
                              "Use **/{rom_name}.srm if saves are sorted into subfolders. "
                              "PPSSPP: {game_id}*  Eden: {title_id}", "Muted", wrap=True))
        form.addRow("Platforms", self.platforms)
        self.form_host = QWidget()
        self.form_host.setLayout(form)
        h.addWidget(self.form_host, 1)

        for edit in (self.name, self.exe, self.args, self.save_dir, self.pattern):
            edit.textChanged.connect(self._store)
        self.platforms.itemChanged.connect(self._store)
        self.list.currentRowChanged.connect(self._load)

        self._refresh_list()
        self.list.setCurrentRow(0)

    def _current(self) -> Emulator | None:
        row = self.list.currentRow()
        return self.cfg.emulators[row] if 0 <= row < len(self.cfg.emulators) else None

    def _refresh_list(self) -> None:
        row = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for e in self.cfg.emulators:
            self.list.addItem(e.name or "Untitled")
        self.list.blockSignals(False)
        if self.cfg.emulators:
            self.list.setCurrentRow(min(max(row, 0), len(self.cfg.emulators) - 1))
        self._load()

    def _load(self, *_):
        emu = self._current()
        self.form_host.setEnabled(emu is not None)
        self.remove.setEnabled(emu is not None)
        self._loading = True
        self.name.setText(emu.name if emu else "")
        self.exe.setText(emu.executable if emu else "")
        self.args.setText(emu.args if emu else "")
        self.save_dir.setText(emu.save_dir if emu else "")
        self.pattern.setText(emu.save_pattern if emu else "")
        for i in range(self.platforms.count()):
            item = self.platforms.item(i)
            on = emu is not None and item.data(Qt.UserRole) in emu.platforms
            item.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self._loading = False

    def _store(self, *_):
        emu = self._current()
        if self._loading or emu is None:
            return
        emu.name = self.name.text().strip()
        emu.executable = self.exe.text().strip()
        emu.args = self.args.text().strip()
        emu.save_dir = self.save_dir.text().strip()
        emu.save_pattern = self.pattern.text().strip()
        emu.platforms = [self.platforms.item(i).data(Qt.UserRole) for i in range(self.platforms.count())
                         if self.platforms.item(i).checkState() == Qt.Checked]
        item = self.list.currentItem()
        if item:
            item.setText(emu.name or "Untitled")

    def _add(self) -> None:
        existing = {e.id for e in self.cfg.emulators}
        n = 1
        while f"emulator{n}" in existing:
            n += 1
        self.cfg.emulators.append(Emulator(id=f"emulator{n}", name="New emulator", executable="",
                                           args='"{rom}"', save_dir=""))
        self._refresh_list()
        self.list.setCurrentRow(len(self.cfg.emulators) - 1)
        self.name.setFocus()
        self.name.selectAll()

    def _remove(self) -> None:
        emu = self._current()
        if emu is None:
            return
        ok = QMessageBox.question(self, "Remove emulator",
                                  f"Remove {emu.name}? Games that use it will need a new emulator.")
        if ok == QMessageBox.Yes:
            self.cfg.emulators.remove(emu)
            self._refresh_list()


class LibraryTab(QWidget):
    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 16)
        v.addWidget(label("ROM folders", "SectionTitle"))
        v.addWidget(label("Savepoint looks for games in these folders and their subfolders.", "Muted", wrap=True))
        self.list = QListWidget()
        self.list.setObjectName("Plain")
        self.list.addItems(cfg.rom_folders)
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        add = QPushButton("Add folder…")
        add.clicked.connect(self._add)
        rem = QPushButton("Remove")
        rem.clicked.connect(self._remove)
        scan = QPushButton("Scan now")
        scan.clicked.connect(lambda: QMessageBox.information(
            self, "Scan", "Folder scanning isn't built yet. Use Add game in the toolbar to add games one at a time."))
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        row.addWidget(scan)
        v.addLayout(row)
        v.addSpacing(8)
        self.samples = QCheckBox("Show sample games")
        self.samples.setChecked(cfg.show_samples)
        self.samples.toggled.connect(lambda on: setattr(self.cfg, "show_samples", on))
        v.addWidget(self.samples)
        v.addWidget(label("Sample games let you try the launcher without emulators. "
                          "Their play and sync are simulated.", "Muted", wrap=True))

    def _add(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose ROM folder")
        if path:
            path = path.replace("/", "\\")
            if path not in self.cfg.rom_folders:
                self.cfg.rom_folders.append(path)
                self.list.addItem(path)

    def _remove(self) -> None:
        row = self.list.currentRow()
        if row >= 0:
            self.cfg.rom_folders.pop(row)
            self.list.takeItem(row)


class StorageTab(QWidget):
    _tested = Signal(str)  # error message, empty when it worked

    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(10)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setVerticalSpacing(10)
        self.device = QLineEdit(cfg.device_name)
        form.addRow("This device's name", self.device)

        self.kind = QComboBox()
        self.kind.addItem("Cloudflare R2", "r2")
        self.kind.addItem("Local or network folder (not built yet)", "folder")
        self.kind.addItem("WebDAV (not built yet)", "webdav")
        form.addRow("Save storage", self.kind)
        v.addLayout(form)

        self.account = QLineEdit(cfg.backend.r2_account)
        self.account.setPlaceholderText("Account ID, or the bucket's S3 API address")
        self.bucket = QLineEdit(cfg.backend.r2_bucket)
        self.access_key = QLineEdit(cfg.backend.r2_access_key)
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.Password)
        form.addRow("Account ID", self.account)
        form.addRow("Bucket", self.bucket)
        form.addRow("Access key ID", self.access_key)
        form.addRow("Secret access key", self.secret)
        self.r2_help = label("In the Cloudflare dashboard, open R2 → Manage API tokens and create a token with "
                             "Object Read & Write permission for this bucket only.", "Muted", wrap=True)
        form.addRow("", self.r2_help)
        self.folder = QLineEdit(cfg.backend.folder_path)
        self.folder.setPlaceholderText(r"e.g. \\NAS\saves or a Google Drive / OneDrive folder")
        self.folder_row = _path_row(self.folder, True, self)
        form.addRow("Folder", self.folder_row)
        self.url = QLineEdit(cfg.backend.webdav_url)
        self.url.setPlaceholderText("https://…")
        self.user = QLineEdit(cfg.backend.webdav_user)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("Stored in Windows Credential Manager")
        form.addRow("Server URL", self.url)
        form.addRow("Username", self.user)
        form.addRow("Password", self.password)
        self.form = form

        self.test_btn = QPushButton("Test connection")
        self.test_btn.clicked.connect(self._test)
        self._tested.connect(self._show_test_result)
        v.addWidget(self.test_btn, 0, Qt.AlignLeft)
        self.test_result = label("", wrap=True)
        self.test_result.hide()
        v.addWidget(self.test_result)

        v.addSpacing(8)
        v.addWidget(label("SYNC", "SectionTitle"))
        self.before = QCheckBox("Download newer saves from the cloud before a game starts")
        self.before.setChecked(cfg.sync_before_launch)
        self.after = QCheckBox("Upload the save when a game closes")
        self.after.setChecked(cfg.sync_after_close)
        v.addWidget(self.before)
        v.addWidget(self.after)
        keep = QHBoxLayout()
        keep.addWidget(label("Keep"))
        self.keep = QSpinBox()
        self.keep.setRange(1, 100)
        self.keep.setValue(cfg.keep_versions)
        keep.addWidget(self.keep)
        keep.addWidget(label("previous versions of each save"))
        keep.addStretch(1)
        v.addLayout(keep)
        v.addStretch(1)

        self.kind.currentIndexChanged.connect(self._show_backend_fields)
        self.kind.setCurrentIndex(max(0, self.kind.findData(cfg.backend.kind)))
        self._show_backend_fields()
        self.access_key.editingFinished.connect(self._show_secret_hint)
        self._show_secret_hint()

    def _show_backend_fields(self, *_):
        kind = self.kind.currentData()
        for w in (self.account, self.bucket, self.access_key, self.secret, self.r2_help):
            self.form.setRowVisible(w, kind == "r2")
        self.form.setRowVisible(self.folder_row, kind == "folder")
        for w in (self.url, self.user, self.password):
            self.form.setRowVisible(w, kind == "webdav")
        self.test_btn.setVisible(kind == "r2")
        self.test_result.hide()

    def _show_secret_hint(self) -> None:
        try:
            saved = load_secret(self.access_key.text().strip())
        except StorageError:
            saved = None
        self.secret.setPlaceholderText("Saved. Leave empty to keep it" if saved
                                       else "Will be kept in Windows Credential Manager")

    def _backend_from_fields(self) -> BackendConfig:
        return BackendConfig(
            kind=self.kind.currentData(),
            r2_account=self.account.text().strip(), r2_bucket=self.bucket.text().strip(),
            r2_access_key=self.access_key.text().strip(),
            folder_path=self.folder.text().strip(),
            webdav_url=self.url.text().strip(), webdav_user=self.user.text().strip())

    def _test(self) -> None:
        backend, secret = self._backend_from_fields(), self.secret.text().strip()
        self.test_btn.setEnabled(False)
        self.test_result.setStyleSheet("")
        self.test_result.setText("Testing…")
        self.test_result.show()

        def work() -> None:
            error = ""
            try:
                create_backend(backend, secret).test()
            except StorageError as exc:
                error = str(exc)
            except Exception as exc:
                error = f"Unexpected problem: {type(exc).__name__}: {exc}"
            try:
                self._tested.emit(error)
            except RuntimeError:
                pass  # Settings was closed meanwhile

        threading.Thread(target=work, name="savepoint-test", daemon=True).start()

    def _show_test_result(self, error: str) -> None:
        self.test_btn.setEnabled(True)
        self.test_result.setStyleSheet(f"color: {'#FF5C7A' if error else '#3DD68C'};")
        self.test_result.setText(error or "Connected. Savepoint can read, write and delete saves in this bucket.")
        self.test_result.show()

    def store_secret(self) -> None:
        """Raises StorageError."""
        secret, access_key = self.secret.text().strip(), self.access_key.text().strip()
        if self.kind.currentData() != "r2" or not secret:
            return
        if not access_key:
            raise StorageError("Enter the access key ID that belongs to the secret access key.")
        save_secret(access_key, secret)

    def store(self) -> None:
        self.cfg.device_name = self.device.text().strip() or "This PC"
        self.cfg.backend = self._backend_from_fields()
        self.cfg.sync_before_launch = self.before.isChecked()
        self.cfg.sync_after_close = self.after.isChecked()
        self.cfg.keep_versions = self.keep.value()


class SettingsDialog(QDialog):
    """Edits a copy of the config; read `result_config` after exec() returns Accepted."""

    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(760, 640)
        self.result_config = copy.deepcopy(cfg)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.addWidget(label("Settings", "DialogTitle"))
        tabs = QTabWidget()
        self.emulators = EmulatorsTab(self.result_config)
        self.library = LibraryTab(self.result_config)
        self.storage = StorageTab(self.result_config)
        tabs.addTab(self.emulators, "Emulators")
        tabs.addTab(self.library, "Library")
        tabs.addTab(self.storage, "Storage && sync")
        self.tabs = tabs
        v.addWidget(tabs, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("Primary")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def _save(self) -> None:
        self.storage.store()
        missing = [e.name or "Untitled" for e in self.result_config.emulators if not e.executable]
        if missing:
            QMessageBox.warning(self, "Missing program", "Choose a program for: " + ", ".join(missing))
            return
        for e in self.result_config.emulators:
            if e.id.startswith("emulator") and e.name:
                slug = re.sub(r"[^a-z0-9]+", "", e.name.lower())
                if slug and all(o.id != slug for o in self.result_config.emulators):
                    e.id = slug
        try:
            self.storage.store_secret()
        except StorageError as exc:
            QMessageBox.warning(self, "Couldn't save the secret access key", str(exc))
            return
        self.accept()
