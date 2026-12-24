"""Load and save settings as JSON in %APPDATA%\\Savepoint\\config.json."""
from __future__ import annotations

import json
import os
import platform
from dataclasses import asdict
from pathlib import Path

from .mock_data import default_emulators
from .models import AppConfig, BackendConfig, Emulator


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "Savepoint" / "config.json"


def default_config() -> AppConfig:
    return AppConfig(
        device_name=platform.node() or "This PC",
        emulators=default_emulators(),
        rom_folders=[r"D:\ROMs"],
        backend=BackendConfig(kind="webdav", webdav_url="https://nas.local/remote.php/dav/files/me/saves"),
    )


def load_config() -> AppConfig:
    path = config_path()
    if not path.exists():
        return default_config()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return AppConfig(
            device_name=raw.get("device_name", "This PC"),
            emulators=[Emulator(**e) for e in raw.get("emulators", [])],
            rom_folders=list(raw.get("rom_folders", [])),
            backend=BackendConfig(**raw.get("backend", {})),
            keep_versions=int(raw.get("keep_versions", 10)),
            sync_before_launch=bool(raw.get("sync_before_launch", True)),
            sync_after_close=bool(raw.get("sync_after_close", True)),
            show_samples=bool(raw.get("show_samples", True)),
        )
    except (OSError, ValueError, TypeError):
        # A broken config shouldn't stop the launcher from opening.
        return default_config()


def save_config(cfg: AppConfig) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    tmp.replace(path)
