"""Sync engine tests. Run with: python -m unittest discover tests"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from savepoint import sync
from savepoint.models import Emulator, Game, SyncState
from savepoint.saves import local_save
from savepoint.storage.base import NotFound, PreconditionFailed, StorageBackend, StorageError

PREFIX = "saves/gba/Game/"


class MemoryStore(StorageBackend):
    def __init__(self):
        self.objects = {}
        self.before_manifest_put = None  # lets a test sneak in another device
        self.fail_on = None

    def get(self, key):
        if key not in self.objects:
            raise NotFound(key)
        data = self.objects[key]
        return data, hashlib.md5(data).hexdigest()

    def put(self, key, data, *, if_match=None, if_absent=False):
        if self.fail_on and self.fail_on in key:
            raise StorageError("offline")
        if key.endswith("manifest.json") and self.before_manifest_put:
            hook, self.before_manifest_put = self.before_manifest_put, None
            hook()
        current = self.get(key)[1] if key in self.objects else None
        if (if_match and current != if_match) or (if_absent and current):
            raise PreconditionFailed(key)
        self.objects[key] = data

    def delete(self, key):
        self.objects.pop(key, None)


class Device:
    def __init__(self, store, folder, name, keep=10):
        self.store, self.name, self.keep = store, name, keep
        self.path = Path(folder) / name / "Game.srm"
        self.base = ""

    def play(self, content):
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_bytes(content)

    @property
    def content(self):
        return self.path.read_bytes() if self.path.exists() else None

    def sync(self, mode=sync.SYNC, restore=""):
        out = sync.run_sync(self.store, sync.SyncRequest(
            PREFIX, sync.SaveFile(self.path, ".srm"), self.base, mode, self.name, self.keep, restore))
        self.base = out.base_hash
        return out


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.store = MemoryStore()
        self.pc = Device(self.store, tmp.name, "pc")
        self.phone = Device(self.store, tmp.name, "phone")

    def history(self):
        return {self.store.objects[k] for k in self.store.objects if "/history/" in k}

    def make_conflict(self):
        self.pc.play(b"one")
        self.pc.sync()
        self.phone.sync()
        self.pc.play(b"pc")
        self.pc.sync()
        self.phone.play(b"phone")

    def test_nothing_anywhere(self):
        self.assertEqual(self.pc.sync().state, SyncState.NO_SAVE)
        self.assertEqual(self.store.objects, {})

    def test_round_trip(self):
        self.pc.play(b"one")
        out = self.pc.sync()
        self.assertEqual((out.state, out.action), (SyncState.SYNCED, "uploaded"))
        self.assertEqual(self.store.objects[PREFIX + "current.srm"], b"one")
        out = self.phone.sync(sync.PULL)
        self.assertEqual((out.action, out.cloud_device, self.phone.content), ("downloaded", "pc", b"one"))
        self.assertEqual(int(self.phone.path.stat().st_mtime), int(self.pc.path.stat().st_mtime))
        self.phone.play(b"two")
        self.phone.sync()
        self.assertEqual(self.pc.sync(sync.PULL).action, "downloaded")
        self.assertEqual(self.pc.content, b"two")
        self.assertEqual(self.pc.sync().action, "")

    def test_pull_never_uploads(self):
        self.pc.play(b"one")
        self.assertEqual(self.pc.sync(sync.PULL).state, SyncState.LOCAL_NEWER)
        self.assertEqual(self.store.objects, {})

    def test_conflict_changes_nothing(self):
        self.make_conflict()
        before = dict(self.store.objects)
        for mode in (sync.PULL, sync.SYNC):
            self.assertEqual(self.phone.sync(mode).state, SyncState.CONFLICT)
        self.assertEqual((self.store.objects, self.phone.content), (before, b"phone"))

    def test_first_sync_with_different_saves_is_a_conflict(self):
        self.pc.play(b"pc")
        self.pc.sync()
        self.phone.play(b"phone")
        self.assertEqual(self.phone.sync().state, SyncState.CONFLICT)

    def test_same_save_on_both_is_not_a_conflict(self):
        self.pc.play(b"same")
        self.pc.sync()
        self.phone.play(b"same")
        self.assertEqual(self.phone.sync().state, SyncState.SYNCED)

    def test_keep_local(self):
        self.make_conflict()
        self.assertEqual(self.phone.sync(sync.KEEP_LOCAL).state, SyncState.SYNCED)
        self.assertEqual(self.history(), {b"one", b"pc", b"phone"})
        self.pc.sync()
        self.assertEqual(self.pc.content, b"phone")

    def test_keep_cloud_puts_local_copy_in_history(self):
        self.make_conflict()
        out = self.phone.sync(sync.KEEP_CLOUD)
        self.assertEqual((out.state, self.phone.content), (SyncState.SYNCED, b"pc"))
        self.assertEqual(self.history(), {b"one", b"pc", b"phone"})
        self.assertEqual(self.pc.sync().state, SyncState.SYNCED)
        # …and it can be brought back.
        lost = next(v for v in out.versions if v.note == "replaced on this device")
        self.phone.sync(sync.RESTORE, lost.file)
        self.assertEqual(self.phone.content, b"phone")

    def test_restore_reaches_other_device_and_keeps_unsynced_progress(self):
        self.pc.play(b"one")
        first = self.pc.sync().versions[0].file
        self.pc.play(b"two")
        self.pc.sync()
        self.phone.sync()
        self.pc.play(b"three, not uploaded")
        self.pc.sync(sync.RESTORE, first)
        self.assertEqual(self.pc.content, b"one")
        self.assertIn(b"three, not uploaded", self.history())
        self.assertEqual(self.phone.sync().action, "downloaded")
        self.assertEqual(self.phone.content, b"one")

    def test_old_versions_are_pruned(self):
        self.pc.keep = 2
        for i in range(6):
            self.pc.play(b"v%d" % i)
            out = self.pc.sync()
        self.assertEqual(self.history(), {b"v3", b"v4", b"v5"})
        self.assertEqual(len(out.versions), 3)

    def test_simultaneous_upload_becomes_a_conflict(self):
        self.make_conflict()
        self.phone.sync(sync.KEEP_LOCAL)
        self.pc.sync()
        self.pc.play(b"pc again")
        self.phone.play(b"phone again")
        self.store.before_manifest_put = self.phone.sync
        self.assertEqual(self.pc.sync().state, SyncState.CONFLICT)
        self.assertEqual(self.pc.content, b"pc again")
        self.assertEqual(self.store.objects[PREFIX + "current.srm"], b"phone again")

    def test_interrupted_upload_leaves_old_save_current(self):
        self.pc.play(b"one")
        self.pc.sync()
        self.pc.play(b"two")
        self.store.fail_on = "manifest"
        with self.assertRaises(StorageError):
            self.pc.sync()
        self.store.fail_on = None
        self.phone.sync()
        self.assertEqual(self.phone.content, b"one")
        self.assertEqual(self.pc.sync().action, "uploaded")

    def test_damaged_content_is_not_written(self):
        self.pc.play(b"one")
        file = self.pc.sync().versions[0].file
        self.store.objects[PREFIX + file] = b"garbage"
        with self.assertRaises(StorageError):
            self.phone.sync()
        self.assertIsNone(self.phone.content)

    def test_damaged_or_newer_manifest_is_left_alone(self):
        self.pc.play(b"one")
        for raw in (b"not json", b"[]", b'{"version": 1}', json.dumps({"version": 2}).encode()):
            self.store.objects = {PREFIX + "manifest.json": raw}
            with self.assertRaises(StorageError):
                self.pc.sync()
            self.assertEqual(self.store.objects, {PREFIX + "manifest.json": raw})

    def test_empty_local_file_does_not_replace_cloud_save(self):
        self.pc.play(b"one")
        self.pc.sync()
        self.pc.play(b"")
        self.pc.sync()
        self.assertEqual(self.pc.content, b"one")


class LocateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.game = Game("x", "Zelda", "snes", r"D:\ROMs\Zelda (USA) [!].sfc", "e")

    def find(self, pattern):
        return local_save(self.game, Emulator("e", "E", "", "", str(self.base), pattern))

    def test_brackets_in_rom_name(self):
        self.assertEqual(self.find("{rom_name}.srm").path, self.base / "Zelda (USA) [!].srm")
        target = self.base / "Snes9x" / "Zelda (USA) [!].srm"
        target.parent.mkdir()
        target.write_bytes(b"x")
        self.assertEqual(self.find("**/{rom_name}.srm").path, target)

    def test_unknown_folder(self):
        save = self.find("**/{rom_name}.srm")
        self.assertEqual((save.path, save.ext), (None, ".srm"))
        with self.assertRaises(sync.SyncError):
            save.write(b"x", 0)

    def test_several_matches_and_unknown_pattern(self):
        for core in "ab":
            (self.base / core).mkdir()
            (self.base / core / "Zelda (USA) [!].srm").write_bytes(b"x")
        with self.assertRaises(sync.SyncError):
            self.find("**/{rom_name}.srm")
        with self.assertRaises(sync.SyncError):
            self.find("{game_id}*")

    def test_cloud_prefix(self):
        self.assertEqual(sync.cloud_prefix(self.game), "saves/snes/Zelda (USA) [!]/")
        self.game.rom_path = "/storage/roms/Zelda (USA) [!].zip"
        self.assertEqual(sync.cloud_prefix(self.game), "saves/snes/Zelda (USA) [!]/")


if __name__ == "__main__":
    unittest.main()
