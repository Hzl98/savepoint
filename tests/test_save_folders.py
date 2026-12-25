"""PSP and Switch saves: game IDs and folder saves."""
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from savepoint.game_ids import GameIdError, game_id, parse_title_id
from savepoint.library_store import _decode
from savepoint.models import Emulator, Game
from savepoint.save_folder import TMP, SaveFolder, pack
from savepoint.saves import local_save, save_files, why_not_found
from savepoint.sync import SyncError


def make_iso(disc_id=b"ULUS-10107"):
    entry = lambda name, sector, size: struct.pack(  # noqa: E731
        "<BBI4xI4x14xB", 33 + len(name), 0, sector, size, len(name)) + name
    iso = bytearray(20 * 2048)
    iso[16 * 2048:16 * 2048 + 6] = b"\x01CD001"
    root = entry(b"\0", 18, 2048) + entry(b"UMD_DATA.BIN", 19, 32)
    iso[16 * 2048 + 156:16 * 2048 + 156 + 34] = entry(b"\0", 18, 2048)
    iso[18 * 2048:18 * 2048 + len(root)] = root
    iso[19 * 2048:19 * 2048 + 20] = disc_id + b"|400F6E7A4"
    return bytes(iso)


def make_cso(iso):
    blocks, table = [], []
    pos = 24 + 4 * (len(iso) // 2048 + 1)
    for i in range(0, len(iso), 2048):
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        data = c.compress(iso[i:i + 2048]) + c.flush()
        plain = i % 4096 == 0
        data = iso[i:i + 2048] if plain else data
        table.append(pos | (0x80000000 if plain else 0))
        blocks.append(data)
        pos += len(data)
    table.append(pos)
    return struct.pack("<4sIQIBBH", b"CISO", 24, len(iso), 2048, 1, 0, 0) + struct.pack(f"<{len(table)}I", *table) \
        + b"".join(blocks)


def make_nsp(files):
    table, names, content = b"", b"", b""
    for name, data in files.items():
        table += struct.pack("<QQI4x", len(content), len(data), len(names))
        names += name.encode() + b"\0"
        content += data
    return struct.pack("<4sII4x", b"PFS0", len(files), len(names)) + table + names + content


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def file(self, path, data=b"x"):
        p = self.dir / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def tree(self, path):
        root = self.dir / path
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class GameIdTest(Base):
    def test_psp(self):
        self.assertEqual(game_id("psp", self.file("a.iso", make_iso())), "ULUS10107")
        self.assertEqual(game_id("psp", self.file("a.cso", make_cso(make_iso()))), "ULUS10107")
        sfo = struct.pack("<4sIIII", b"\0PSF", 0x101, 36, 44, 1) + struct.pack("<HHIII", 0, 0x204, 10, 16, 0) \
            + b"DISC_ID\0" + b"ULUS10107\0"
        pbp = b"\0PBP" + struct.pack("<III", 0x10000, 40, 40 + len(sfo)) + bytes(24) + sfo
        self.assertEqual(game_id("psp", self.file("a.pbp", pbp)), "ULUS10107")

    def test_unreadable(self):
        for i, data in enumerate((b"", b"nonsense" * 9000, b"CISO", b"\0PBP", make_iso(b"../../evil"))):
            with self.assertRaises(GameIdError):
                game_id("psp", self.file(f"{i}.iso", data))
        with self.assertRaises(GameIdError):
            game_id("psp", self.dir / "missing.iso")

    def test_switch(self):
        name = "Pokemon Legends Arceus [01001f5010DFA000][v0][Base](eShop).nsp"
        self.assertEqual(game_id("switch", Path(name)), "01001F5010DFA000")
        with self.assertRaises(GameIdError):
            game_id("switch", Path("Pokemon.nsp"))

    def test_switch_id_inside_file(self):
        xml = b"<ContentMeta><Type>Patch</Type><Id>0x010055d009f78800</Id></ContentMeta>"
        ticket = {"a.nca": b"x" * 50, "01001f5010dfa000000000000000000b.tik": b"t"}
        for i, (files, expected) in enumerate((
                (ticket, "01001F5010DFA000"),
                ({"a.nca": b"x" * 50, "b.cnmt.xml": xml}, "010055D009F78000"),       # an update
                ({"0100ff500e34b0010000000000000000.tik": b""}, "0100FF500E34A000"))):  # DLC
            # What's inside wins over the file name.
            rom = self.file(f"{i} [0100A9400C9C2000].nsp", make_nsp(files))
            self.assertEqual(game_id("switch", rom), expected)
        rom = self.file("Engage [0100a6301214e000].nsp", make_nsp({"a.nca": b"x"}))
        self.assertEqual(game_id("switch", rom), "0100A6301214E000")

    def test_switch_id_unreadable(self):
        good = make_nsp({"a.nca": b"x", "b.cnmt.xml": b"<Id>nope</Id>"})
        huge = struct.pack("<4sII4x", b"PFS0", 0xFFFFFFFF, 0xFFFFFFFF)
        for i, data in enumerate((b"", b"PFS0", good, good[:30], huge, b"HEAD" * 99)):
            with self.subTest(i), self.assertRaises(GameIdError):
                game_id("switch", self.file(f"{i}.nsp", data))

    def test_parse_title_id(self):
        self.assertEqual(parse_title_id("0100ff500e34a800"), "0100FF500E34A000")
        for bad in ("", "0100", "0200FF500E34A000", "0100FF500E34A00G", "0100FF500E34A0000", "../0100FF500E34A"):
            self.assertIsNone(parse_title_id(bad))

    def test_typed_title_id(self):
        old = {"id": "x", "title": "G", "platform": "switch", "rom_path": str(self.dir / "G.nsp"), "emulator_id": "e"}
        emu = Emulator("e", "Eden", "", "", str(self.dir), "{title_id}")
        self.assertIsNone(save_files(_decode(old), emu))  # library.json from before this field
        save = self.file("0100A9400C9C2000/main")
        self.assertEqual(save_files(_decode({**old, "title_id": "0100A9400C9C2000"}), emu), [save])


class FolderTest(Base):
    def save(self, platform, rom, folder, pattern):
        self.game = Game("x", "Game", platform, str(self.dir / rom), "e")
        self.emu = Emulator("e", "E", "", "", str(self.dir / folder), pattern)
        return local_save(self.game, self.emu)

    def test_psp_round_trip(self):
        self.file("g.iso", make_iso())
        for pattern in ("{game_id}*", "**/{game_id}*"):
            with self.subTest(pattern):
                root = Path("pc" + str(len(pattern)))
                self.file(root / "ULUS10107VP0000/GOT.SYS", b"slot0")
                self.file(root / "ULUS10107VP0001/GOT.SYS", b"slot1")
                self.file(root / "ULUS10505/SYSTEM.DAT", b"other game")
                data = self.save("psp", "g.iso", root, pattern).read()
                self.assertEqual(len(save_files(self.game, self.emu)), 2)
                other = Path("phone" + str(len(pattern)))
                self.file(other / "ULUS10107OLD/GOT.SYS", b"deleted elsewhere")
                self.file(other / "ULUS10505/SYSTEM.DAT", b"keep me")
                target = self.save("psp", "g.iso", other, pattern)
                target.write(data.data, data.modified)
                self.assertEqual(self.tree(other), {
                    "ULUS10107VP0000/GOT.SYS": b"slot0", "ULUS10107VP0001/GOT.SYS": b"slot1",
                    "ULUS10505/SYSTEM.DAT": b"keep me"})
                self.assertEqual(target.read().hash, data.hash)

    def test_psp_first_download(self):
        self.file("g.iso", make_iso())
        target = self.save("psp", "g.iso", "new/SAVEDATA", "**/{game_id}*")
        self.assertIsNone(target.read())
        target.write(pack({"ULUS10107A/F": b"1"}), 1000)
        self.assertEqual(self.tree("new/SAVEDATA"), {"ULUS10107A/F": b"1"})

    def test_switch_ignores_user_folder_name(self):
        rom = "Game [0100A9400C9C2000].nsp"
        self.file("pc/USERA/0100A9400C9C2000/sub/main", b"1")
        data = self.save("switch", rom, "pc", "*/{title_id}").read()
        (self.dir / "phone/USERB").mkdir(parents=True)
        self.save("switch", rom, "phone/USERB", "{title_id}").write(data.data, data.modified)
        self.assertEqual(self.tree("phone"), {"USERB/0100A9400C9C2000/sub/main": b"1"})

    def test_wildcard_in_save_folder(self):
        rom = "Game [0100A9400C9C2000].nsp"
        save = self.file("pc [new]/0000/USERA/0100A9400C9C2000/main", b"1")
        found = self.save("switch", rom, "pc [new]/0000/*", "{title_id}")
        self.assertEqual((found.root, save_files(self.game, self.emu)), (save.parent, [save]))
        self.file("pc [new]/0000/USERB/0100A9400C9C2000/main", b"2")
        with self.assertRaises(SyncError):
            self.save("switch", rom, "pc [new]/0000/*", "{title_id}")
        # Never saved: don't create a folder that's really called "*".
        with self.assertRaises(SyncError):
            self.save("switch", rom, "new/*", "{title_id}").write(pack({"main": b"1"}), 0)

    def test_two_users_are_ambiguous(self):
        for user in "AB":
            self.file(f"pc/{user}/0100A9400C9C2000/main")
        with self.assertRaises(SyncError):
            self.save("switch", "[0100A9400C9C2000].nsp", "pc", "*/{title_id}")

    def test_hash_ignores_dates(self):
        f = self.file("s/A/F", b"1")
        folder = SaveFolder(self.dir / "s", "A*")
        first = folder.read().hash
        os.utime(f, (5, 5))
        self.assertEqual(folder.read().hash, first)

    def test_failed_write_puts_old_save_back(self):
        old = {"A1/F": b"old1", "A2/F": b"old2", "B/F": b"other"}
        for name, content in old.items():
            self.file("s/" + name, content)
        folder, real = SaveFolder(self.dir / "s", "A*"), os.replace
        new = pack({"A1/F": b"new", "A3/F": b"new"})
        for fail_at in range(1, 6):
            calls = 0

            def flaky(src, dst):
                nonlocal calls
                calls += 1
                if calls == fail_at:
                    raise PermissionError("in use")
                real(src, dst)

            with self.subTest(fail_at), mock.patch("os.replace", flaky):
                if fail_at <= 4:
                    with self.assertRaises(SyncError):
                        folder.write(new, 1000)
                    self.assertEqual(self.tree("s"), old)

    def test_crash_during_write_is_undone(self):
        self.file(f"s/{TMP}/old/A1/F", b"old")
        self.file("s/A1/F", b"new")
        SaveFolder(self.dir / "s", "A*").read()
        self.assertEqual(self.tree("s"), {"A1/F": b"old"})

    def test_unexpected_files_are_refused(self):
        self.file("s/A1/F", b"old")
        folder = SaveFolder(self.dir / "s", "A*")
        for name in ("../A", "A/../../x", "B/F", "/A", "A\\..\\x", "A/C:x"):
            with self.subTest(name), self.assertRaises(SyncError):
                folder.write(pack({name: b"evil"}), 0)
        for data in (b"not a zip", pack({})):
            with self.assertRaises(SyncError):
                folder.write(data, 0)
        self.assertEqual(self.tree("s"), {"A1/F": b"old"})

    def test_explains_why(self):
        self.save_error = why_not_found(Game("x", "G", "switch", "Game.nsp", "e"),
                                        Emulator("e", "Eden", "", "", str(self.dir), "{title_id}"))
        self.assertIn("title ID", self.save_error)


if __name__ == "__main__":
    unittest.main()
