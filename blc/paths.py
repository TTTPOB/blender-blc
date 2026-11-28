"""Locations of configuration, cached output, and local state."""

import os
import sys
from pathlib import Path


def _base_dir(override: str, env: str, default: str) -> Path:
    if value := os.environ.get(override):
        return Path(value).expanduser()
    return Path(os.environ.get(env) or default).expanduser() / "blc"


def config_dir() -> Path:
    if sys.platform == "win32":
        return _base_dir("BLC_CONFIG_DIR", "APPDATA", "~/AppData/Roaming")
    return _base_dir("BLC_CONFIG_DIR", "XDG_CONFIG_HOME", "~/.config")


def state_dir() -> Path:
    if sys.platform == "win32":
        return _base_dir("BLC_STATE_DIR", "LOCALAPPDATA", "~/AppData/Local")
    return _base_dir("BLC_STATE_DIR", "XDG_STATE_HOME", "~/.local/state")


def cache_dir() -> Path:
    if sys.platform == "win32":
        if value := os.environ.get("BLC_CACHE_DIR"):
            return Path(value).expanduser()
        return Path(os.environ.get("LOCALAPPDATA") or "~/AppData/Local").expanduser() / "blc" / "cache"
    return _base_dir("BLC_CACHE_DIR", "XDG_CACHE_HOME", "~/.cache")


def config_path() -> Path:
    return config_dir() / "config.toml"


def state_db_path() -> Path:
    return state_dir() / "state.db"
