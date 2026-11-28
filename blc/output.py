"""Output contract: one JSON object per run, exit codes, JSON usage errors.

Success: one JSON object on stdout, exit 0. Failure: stdout empty, one JSON
object on stderr. Both carry ``instance`` and ``instance_source`` (``None``
when the command does not target an instance).
"""

import argparse
import json
import sys
from typing import Any, NoReturn

from blc.errors import BlcError, UsageError

INTERRUPTED_EXIT = 130


def _write(stream, payload: dict[str, Any]) -> None:
    # ASCII escapes keep the JSON intact whatever the stream encoding is
    # (Windows pipes default to the ANSI code page).
    stream.write(json.dumps(payload) + "\n")
    stream.flush()


def emit_ok(
    payload: dict[str, Any], *, instance: str | None = None, source: str | None = None
) -> int:
    _write(sys.stdout, {"instance": instance, "instance_source": source, **payload})
    return 0


def emit_error(
    error: BlcError, *, instance: str | None = None, source: str | None = None
) -> int:
    _write(
        sys.stderr,
        {
            "instance": instance,
            "instance_source": source,
            "code": error.code,
            "stage": error.stage,
            "message": error.message,
            **error.details,
        },
    )
    return error.exit_code


def emit_interrupted(*, instance: str | None = None, source: str | None = None) -> int:
    _write(
        sys.stderr,
        {
            "instance": instance,
            "instance_source": source,
            "code": "interrupted",
            "stage": "interrupted",
            "message": "Interrupted; the Blender-side outcome is unknown.",
        },
    )
    return INTERRUPTED_EXIT


class JsonArgumentParser(argparse.ArgumentParser):
    """ArgumentParser whose usage errors become ``UsageError`` (exit 2, JSON)."""

    def error(self, message: str) -> NoReturn:
        raise UsageError("usage", message, stage="arguments", usage=self.format_usage().strip())
