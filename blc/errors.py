"""Domain errors shared by every module.

Each error class fixes the process exit code. ``code`` is a stable
machine-readable slug, ``stage`` names the step that failed, and ``details``
carries extra JSON fields (for example Blender's stdout/stderr).
Modules raise these; only ``blc.output`` renders them.
"""

from typing import Any


class BlcError(Exception):
    exit_code = 7

    def __init__(self, code: str, message: str, *, stage: str, **details: Any):
        super().__init__(message)
        self.code = code
        self.message = message
        self.stage = stage
        self.details = details


class BlenderError(BlcError):
    """Blender replied with ``status: error`` (not necessarily an exception)."""

    exit_code = 1


class UsageError(BlcError):
    exit_code = 2


class ConnectError(BlcError):
    """Could not connect before sending anything (DNS, refused, connect timeout)."""

    exit_code = 3


class ReplyTimeout(BlcError):
    """Connected, then timed out writing or reading: execution outcome unknown."""

    exit_code = 4


class ConfigError(BlcError):
    """Configuration, session state, or instance selection failed."""

    exit_code = 5


class ReplyError(BlcError):
    """Reply missing, truncated, or malformed, or transport broke: outcome unknown."""

    exit_code = 6


class LocalError(BlcError):
    """Local input, output, disk, or installation failure."""

    exit_code = 7
