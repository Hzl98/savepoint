"""Sample emulators and games so the UI can be explored before the
ROM scanner and sync engine exist. Replace with real data later."""
from __future__ import annotations

from datetime import datetime, timedelta

from .models import Emulator, Game, SaveVersion, SyncState

HANDHELD = "Retroid Pocket 5"
PHONE = "Pixel 8"


def default_emulators() -> list[Emulator]:
    return [
        Emulator(
            id="retroarch",
            name="RetroArch",
            executable=r"C:\Emulators\RetroArch\retroarch.exe",
            args=r'-L cores\{core}_libretro.dll "{rom}"',
            save_dir=r"C:\Emulators\RetroArch\saves",
            save_pattern="{rom_name}.srm",
            platforms=["snes", "gba", "n64", "ps1"],
        ),
        Emulator(
            id="ppsspp",
            name="PPSSPP",
            executable=r"C:\Emulators\PPSSPP\PPSSPPWindows64.exe",
            args='"{rom}"',
            save_dir=r"C:\Emulators\PPSSPP\memstick\PSP\SAVEDATA",
            save_pattern="{game_id}*",
            platforms=["psp"],
        ),
        Emulator(
            id="melonds",
            name="melonDS",
            executable=r"C:\Emulators\melonDS\melonDS.exe",
            args='"{rom}"',
            save_dir=r"C:\Emulators\melonDS\saves",
            save_pattern="{rom_name}.sav",
            platforms=["nds"],
        ),
        Emulator(
            id="azahar",
            name="Azahar",
            executable=r"C:\Emulators\Azahar\azahar.exe",
            args='"{rom}"',
            save_dir=r"%APPDATA%\Azahar\sdmc",
            save_pattern="{title_id}",
            platforms=["3ds"],
        ),
        Emulator(
            id="dolphin",
            name="Dolphin",
            executable=r"C:\Emulators\Dolphin\Dolphin.exe",
            args='-b -e "{rom}"',
            save_dir=r"%USERPROFILE%\Documents\Dolphin Emulator\GC",
            save_pattern="{game_id}*.gci",
            platforms=["gc"],
        ),
    ]


def _history(now: datetime, entries: list[tuple[float, str]], size: int) -> list[SaveVersion]:
    return [SaveVersion(now - timedelta(hours=h), dev, size) for h, dev in entries]


def sample_games(device: str = "Desktop-PC") -> list[Game]:
    now = datetime.now().replace(second=0, microsecond=0)
    h = lambda hours: now - timedelta(hours=hours)  # noqa: E731

    def g(**kw) -> Game:
        return Game(demo=True, **kw)

    return [
        # g(id="chrono", title="Chrono Trigger", platform="snes", core="snes9x",
        #   rom_path=r"D:\ROMs\SNES\Chrono Trigger.sfc", emulator_id="retroarch",
        #   sync_state=SyncState.SYNCED, last_played=h(3), playtime_minutes=1265,
        #   local_save_time=h(3), cloud_save_time=h(3), cloud_device=device, save_size=8192,
        #   favorite=True,
        #   versions=_history(now, [(3, device), (27, HANDHELD), (50, HANDHELD), (96, device)], 8192)),
        # g(id="smetroid", title="Super Metroid", platform="snes", core="snes9x",
        #   rom_path=r"D:\ROMs\SNES\Super Metroid.sfc", emulator_id="retroarch",
        #   sync_state=SyncState.CLOUD_NEWER, last_played=h(70), playtime_minutes=410,
        #   local_save_time=h(70), cloud_save_time=h(9), cloud_device=HANDHELD, save_size=8192,
        #   versions=_history(now, [(9, HANDHELD), (70, device)], 8192)),
        # g(id="emerald", title="Pokémon Emerald", platform="gba", core="mgba",
        #   rom_path=r"D:\ROMs\GBA\Pokemon Emerald.gba", emulator_id="retroarch",
        #   sync_state=SyncState.CONFLICT, last_played=h(20), playtime_minutes=2930,
        #   local_save_time=h(20), cloud_save_time=h(14), cloud_device=PHONE, save_size=131072,
        #   favorite=True,
        #   versions=_history(now, [(14, PHONE), (44, device), (120, PHONE)], 131072)),
        # g(id="minish", title="The Legend of Zelda: The Minish Cap", platform="gba", core="mgba",
        #   rom_path=r"D:\ROMs\GBA\Minish Cap.gba", emulator_id="retroarch",
        #   sync_state=SyncState.SYNCED, last_played=h(150), playtime_minutes=520,
        #   local_save_time=h(150), cloud_save_time=h(150), cloud_device=device, save_size=8192,
        #   versions=_history(now, [(150, device)], 8192)),
        # g(id="fusion", title="Metroid Fusion", platform="gba", core="mgba",
        #   rom_path=r"D:\ROMs\GBA\Metroid Fusion.gba", emulator_id="retroarch",
        #   sync_state=SyncState.SYNCED, last_played=h(400), playtime_minutes=315,
        #   local_save_time=h(400), cloud_save_time=h(400), cloud_device=HANDHELD, save_size=32768,
        #   versions=_history(now, [(400, HANDHELD)], 32768)),
        # g(id="fft", title="Final Fantasy Tactics", platform="ps1", core="mednafen_psx_hw",
        #   rom_path=r"D:\ROMs\PS1\Final Fantasy Tactics.chd", emulator_id="retroarch",
        #   sync_state=SyncState.LOCAL_NEWER, last_played=h(1), playtime_minutes=1840,
        #   local_save_time=h(1), cloud_save_time=h(30), cloud_device=device, save_size=131072,
        #   versions=_history(now, [(30, device), (75, HANDHELD)], 131072)),
        # g(id="sotn", title="Castlevania: Symphony of the Night", platform="ps1", core="mednafen_psx_hw",
        #   rom_path=r"D:\ROMs\PS1\Symphony of the Night.chd", emulator_id="retroarch",
        #   sync_state=SyncState.SYNCED, last_played=h(240), playtime_minutes=780,
        #   local_save_time=h(240), cloud_save_time=h(240), cloud_device=device, save_size=131072,
        #   versions=_history(now, [(240, device), (300, device)], 131072)),
        # g(id="mhfu", title="Monster Hunter Freedom Unite", platform="psp",
        #   rom_path=r"D:\ROMs\PSP\MHFU.iso", emulator_id="ppsspp",
        #   sync_state=SyncState.SYNCED, last_played=h(30), playtime_minutes=6120,
        #   local_save_time=h(30), cloud_save_time=h(30), cloud_device=PHONE, save_size=1572864,
        #   favorite=True,
        #   versions=_history(now, [(30, PHONE), (52, device), (75, PHONE)], 1572864)),
        # g(id="p3p", title="Persona 3 Portable", platform="psp",
        #   rom_path=r"D:\ROMs\PSP\Persona 3 Portable.iso", emulator_id="ppsspp",
        #   sync_state=SyncState.NO_SAVE),
        # g(id="hgss", title="Pokémon HeartGold", platform="nds",
        #   rom_path=r"D:\ROMs\NDS\Pokemon HeartGold.nds", emulator_id="melonds",
        #   sync_state=SyncState.SYNCED, last_played=h(55), playtime_minutes=1475,
        #   local_save_time=h(55), cloud_save_time=h(55), cloud_device=HANDHELD, save_size=524288,
        #   versions=_history(now, [(55, HANDHELD), (80, device)], 524288)),
        # g(id="fea", title="Fire Emblem Awakening", platform="3ds",
        #   rom_path=r"D:\ROMs\3DS\Fire Emblem Awakening.3ds", emulator_id="azahar",
        #   sync_state=SyncState.CLOUD_NEWER, last_played=h(200), playtime_minutes=980,
        #   local_save_time=h(200), cloud_save_time=h(26), cloud_device=HANDHELD, save_size=262144,
        #   versions=_history(now, [(26, HANDHELD), (200, device)], 262144)),
        # g(id="windwaker", title="The Wind Waker", platform="gc",
        #   rom_path=r"D:\ROMs\GameCube\The Wind Waker.rvz", emulator_id="dolphin",
        #   sync_state=SyncState.SYNCED, last_played=h(600), playtime_minutes=1210,
        #   local_save_time=h(600), cloud_save_time=h(600), cloud_device=device, save_size=65536,
        #   versions=_history(now, [(600, device)], 65536)),
        # g(id="sm64", title="Super Mario 64", platform="n64", core="mupen64plus_next",
        #   rom_path=r"D:\ROMs\N64\Super Mario 64.z64", emulator_id="retroarch",
        #   sync_state=SyncState.ERROR, last_played=h(48), playtime_minutes=290,
        #   local_save_time=h(48), cloud_save_time=h(120), cloud_device=device, save_size=2048,
        #   versions=_history(now, [(120, device)], 2048)),
    ]
