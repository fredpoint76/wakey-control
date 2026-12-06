"""Configuration : ~/.config/wakey/config.toml

    mac = "AA:BB:CC:DD:EE:FF"
    channel = 2
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "wakey" / "config.toml"


def load() -> dict:
    path = config_path()
    if not path.exists():
        return {}
    with path.open("rb") as f:
        return tomllib.load(f)


def save_mac(mac: str, channel: int = 2) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'mac = "{mac.upper()}"\nchannel = {channel}\n', encoding="utf-8")
    return path
