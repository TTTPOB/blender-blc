"""TOML configuration for Blender instances."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigError
from .paths import config_path


@dataclass(frozen=True)
class Instance:
    name: str
    host: str
    port: int
    launch: tuple[str, ...] | None


@dataclass(frozen=True)
class Config:
    path: Path
    instances: dict[str, Instance]
    implicit: bool


def load_config(path: Path | None = None) -> Config:
    if path is None:
        path = config_path()
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except FileNotFoundError:
        local = Instance("local", "127.0.0.1", 9876, None)
        return Config(path, {local.name: local}, implicit=True)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(
            "config_read_failed", f"Cannot read configuration: {exc}",
            stage="config", path=str(path),
        ) from exc

    entries = data.get("instances")
    if not isinstance(entries, dict) or not entries:
        raise ConfigError(
            "invalid_config", "Expected a non-empty [instances] table",
            stage="config", path=str(path),
        )
    instances = {name: _parse_instance(name, entry, path) for name, entry in entries.items()}
    return Config(path, instances, implicit=False)


def _parse_instance(name: str, entry: object, path: Path) -> Instance:
    if not isinstance(entry, dict):
        problem = "expected an instance table"
    else:
        host = entry.get("host")
        port = entry.get("port")
        launch = entry.get("launch")
        if not isinstance(host, str) or not host:
            problem = "host must be a non-empty string"
        elif type(port) is not int or not 1 <= port <= 65535:
            problem = "port must be an integer from 1 to 65535"
        elif launch is not None and (
            not isinstance(launch, list) or not launch
            or not all(isinstance(arg, str) for arg in launch)
        ):
            problem = "launch must be a non-empty array of strings"
        else:
            return Instance(name, host, port, tuple(launch) if launch is not None else None)
    raise ConfigError(
        "invalid_instance", f"Instance {name!r}: {problem}",
        stage="config", path=str(path), name=name,
    )
