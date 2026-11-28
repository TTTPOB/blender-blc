"""Select a configured instance without contacting Blender."""

import os

from . import state
from .config import Config, Instance
from .errors import ConfigError


def _choices(config: Config) -> list[dict[str, str | int]]:
    return [
        {"name": instance.name, "host": instance.host, "port": instance.port}
        for instance in config.instances.values()
    ]


def _require_instance(config: Config, name: str, source: str) -> Instance:
    if name not in config.instances:
        message = f"Unknown instance {name!r}"
        if source == "session":
            message = f"The session's saved instance {name!r} is no longer configured"
        raise ConfigError(
            "unknown_instance", message, stage="selection", instance=name,
            instance_source=source, instances=_choices(config),
        )
    return config.instances[name]


def resolve_instance(config: Config, flag: str | None) -> tuple[Instance, str]:
    if flag is not None:
        return _require_instance(config, flag, "flag"), "flag"
    if name := os.environ.get("BLC_INSTANCE"):
        return _require_instance(config, name, "env"), "env"
    if (session := state.current_session()) is not None:
        if (name := state.get_session_instance(session)) is not None:
            return _require_instance(config, name, "session"), "session"
    if len(config.instances) == 1:
        return next(iter(config.instances.values())), "implicit" if config.implicit else "only"
    raise ConfigError(
        "no_instance_selected", "No instance selected", stage="selection",
        instances=_choices(config), hints=["blc use NAME", "blc -i NAME", "BLC_INSTANCE"],
    )


def use_instance(config: Config, name: str) -> None:
    _require_instance(config, name, "use")
    session = state.current_session()
    if session is None:
        raise ConfigError(
            "no_session", "No session detected; use -i or BLC_INSTANCE instead",
            stage="session", hints=["blc -i NAME", "BLC_INSTANCE"],
        )
    state.set_session_instance(session, name)
