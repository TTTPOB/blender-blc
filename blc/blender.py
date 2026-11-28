"""Run Blender operations and recover their stashed results."""

import base64
import hashlib
import json
import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Protocol

from blc.errors import BlcError, BlenderError, ConnectError, LocalError, ReplyError, ReplyTimeout, UsageError
from blc.paths import cache_dir
from blc.transport import execute, reject_non_finite

# A 40 KiB chunk encodes to about 54 KiB, below the GUI's measured 64 KiB buffer.
_CHUNK_SIZE = 40 * 1024
_FETCH_WORKERS = 4
_CHUNK_TIMEOUT = 10.0
_DROP_TIMEOUT = 3.0


class _Endpoint(Protocol):
    @property
    def host(self) -> str: ...

    @property
    def port(self) -> int: ...


@cache
def _source(name: str) -> str:
    return files("blc").joinpath("snippets", f"{name}.py.txt").read_text(encoding="utf-8")


def _run(instance: _Endpoint, operation: str, timeout: float, **params) -> dict:
    encoded = json.dumps({"op": operation, **params})
    common = "" if operation == "info" else _source("image") + "\n"
    code = f"import json\n_BLC = json.loads({encoded!r})\n" + common + _source(operation)
    reply = execute(instance.host, instance.port, code, strict_json=True, read_timeout=timeout)
    result = reply.result
    if "error" in result:
        # Anticipated Blender-side failures reported by our snippets.
        error = result["error"]
        exc = BlenderError(error["code"], error["message"], stage="execute", stdout=reply.stdout, stderr=reply.stderr)
        exc.details["message"] = error["message"]
        raise exc
    return result


def info(instance: _Endpoint, *, timeout: float) -> dict:
    return _run(instance, "info", timeout)


def execute_code(instance: _Endpoint, code: str, *, strict_json: bool, timeout: float) -> dict:
    # A per-call token distinguishes blc's own data from ordinary user data.
    marker = uuid.uuid4().hex
    finish = _source("image") + "\n" + _source("exec")
    # Compiling the user's code separately keeps its own line numbers in tracebacks.
    wrapped = (
        "import builtins as _blc_builtins\n"
        "try:\n"
        f"    _blc_builtins.exec(_blc_builtins.compile({code!r}, '<code>', 'exec'), _blc_builtins.globals())\n"
        "except Exception:\n"
        f"    _blc_builtins.exec({_source('partial')!r}, "
        f"{{'namespace': _blc_builtins.globals(), 'marker': {marker!r}}})\n"
        "    raise\n"
        f"_blc_builtins.exec({finish!r}, "
        f"{{'namespace': _blc_builtins.globals(), 'strict_json': {strict_json!r}, 'marker': {marker!r}}})\n"
        "del _blc_builtins\n"
    )
    try:
        reply = execute(instance.host, instance.port, wrapped, strict_json=strict_json, read_timeout=timeout)
    except BlenderError as exc:
        before, found, partial = exc.details.get("stdout", "").rpartition(f"\n{marker} ")
        if found:
            exc.details["stdout"] = before
            exc.details["partial_result"] = json.loads(partial)
        raise
    result = reply.result
    if result.get("_blc_chunked") == marker:
        result = _fetch_json(instance, result)
    return {"result": result, "stdout": reply.stdout, "stderr": reply.stderr}


def fetch(instance: _Endpoint, entry_id: str | None = None, *, out: Path | None = None) -> dict:
    if entry_id is None and out is not None:
        raise UsageError("fetch_id_required", "Pass a stash ID with -o", stage="arguments")
    metadata = _run(instance, "metadata", _CHUNK_TIMEOUT, id=entry_id)
    if entry_id is None:
        return metadata
    if metadata["kind"] == "image":
        return _fetch_image(instance, metadata, out)
    if out is not None:
        raise UsageError("fetch_not_image", "-o is only supported for stashed images", stage="arguments")
    return {"result": _fetch_json(instance, metadata), "stdout": "", "stderr": ""}


def screenshot(
    instance: _Endpoint, *, max_size: int | None = None, out: Path | None = None, timeout: float,
) -> dict:
    metadata = _run(instance, "screenshot", timeout, max_size=max_size)
    return _fetch_image(instance, metadata, out)


def render(
    instance: _Endpoint, *, camera: str | None = None, frame: int | None = None,
    resolution: tuple[int, int] | None = None, percentage: int | None = None,
    samples: int | None = None, engine: str | None = None, out: Path | None = None,
    timeout: float,
) -> dict:
    metadata = _run(instance, "render", timeout, camera=camera, frame=frame, resolution=resolution,
                    percentage=percentage, samples=samples, engine=engine)
    return _fetch_image(instance, metadata, out)


def _fetch_bytes(instance: _Endpoint, metadata: dict) -> bytearray:
    entry_id, size = metadata["id"], metadata["size"]

    def fetch_chunk(offset: int) -> bytes:
        length = min(_CHUNK_SIZE, size - offset)
        reply = _run(instance, "chunk", _CHUNK_TIMEOUT, id=entry_id, offset=offset, size=length)
        return base64.b64decode(reply["data"])

    data = bytearray()
    try:
        with ThreadPoolExecutor(max_workers=_FETCH_WORKERS) as pool:
            # One GUI timer tick can service several ready connections.
            batch_size = _CHUNK_SIZE * _FETCH_WORKERS
            for start in range(0, size, batch_size):
                offsets = range(start, min(size, start + batch_size), _CHUNK_SIZE)
                for chunk in pool.map(fetch_chunk, offsets):
                    data.extend(chunk)
        if hashlib.sha256(data).hexdigest() != metadata["sha256"]:
            raise ReplyError("checksum_mismatch", "Result SHA-256 verification failed", stage="fetch")
    except (ConnectError, ReplyTimeout, ReplyError, BlenderError) as exc:
        details = {key: metadata[key] for key in ("id", "size", "sha256", "width", "height") if key in metadata}
        raise ReplyError(
            "fetch_failed",
            f"Blender produced the result, but it could not be fetched ({exc.code}). "
            f"Run `blc fetch {entry_id}` on the same instance to re-fetch it, if still stashed. "
            "Do not rerun the original operation just to retrieve its result.",
            stage="fetch", cause_code=exc.code, **details,
        ) from exc
    return data


def _drop(instance: _Endpoint, entry_id: str) -> None:
    # The verified result is already available; stale entries are bounded by the stash limit.
    try:
        _run(instance, "drop", _DROP_TIMEOUT, id=entry_id)
    except BlcError:
        pass


def _fetch_json(instance: _Endpoint, metadata: dict) -> dict:
    result = json.loads(_fetch_bytes(instance, metadata), parse_constant=reject_non_finite)
    _drop(instance, metadata["id"])
    return result


def _fetch_image(instance: _Endpoint, metadata: dict, out: Path | None) -> dict:
    data = _fetch_bytes(instance, metadata)
    temp = None
    try:
        target = (out if out is not None else cache_dir() / "images" / f"{uuid.uuid4().hex}.png").absolute()
        if out is None:
            target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=target.parent, delete=False) as file:
                temp = Path(file.name)
                file.write(data)
            os.replace(temp, target)
            temp = None
        finally:
            if temp is not None:
                temp.unlink()
    except OSError as exc:
        raise LocalError("image_write_failed", f"Could not save image: {exc}", stage="write") from exc
    _drop(instance, metadata["id"])
    return {"path": str(target), "width": metadata["width"], "height": metadata["height"], "bytes": metadata["size"]}


def stop_process(instance: _Endpoint, *, pid: int, force: bool, timeout: float) -> None:
    """Exit Blender if it is ``pid`` and has no unsaved changes (unless forced).

    On success Blender exits without replying, so the caller sees a ReplyError.
    """
    _run(instance, "stop", timeout, pid=pid, force=force)
