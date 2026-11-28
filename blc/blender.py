"""Run bundled Blender operations and fetch images to the client filesystem."""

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

from blc.errors import BlcError, BlenderError, LocalError, ReplyError
from blc.paths import cache_dir
from blc.transport import execute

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
def _source(operation: str) -> str:
    snippets = files("blc").joinpath("snippets")
    names = (operation,) if operation == "info" else ("image", operation)
    return "\n".join(snippets.joinpath(f"{name}.py.txt").read_text(encoding="utf-8") for name in names)


def _run(instance: _Endpoint, operation: str, timeout: float, **params) -> dict:
    encoded = json.dumps({"op": operation, **params})
    code = f"import json\n_BLC = json.loads({encoded!r})\n" + _source(operation)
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


def _fetch_image(instance: _Endpoint, metadata: dict, out: Path | None) -> dict:
    image_id, expected_hash = metadata["id"], metadata["sha256"]
    size, width, height = metadata["size"], metadata["width"], metadata["height"]

    def fetch_chunk(offset: int) -> bytes:
        length = min(_CHUNK_SIZE, size - offset)
        reply = _run(instance, "chunk", _CHUNK_TIMEOUT, id=image_id, offset=offset, size=length)
        return base64.b64decode(reply["data"])

    temp = None
    try:
        target = (out if out is not None else cache_dir() / "images" / f"{uuid.uuid4().hex}.png").absolute()
        if out is None:
            target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=target.parent, delete=False) as file:
                temp = Path(file.name)
                digest = hashlib.sha256()
                with ThreadPoolExecutor(max_workers=_FETCH_WORKERS) as pool:
                    # One GUI timer tick can service several ready connections.
                    batch_size = _CHUNK_SIZE * _FETCH_WORKERS
                    for start in range(0, size, batch_size):
                        offsets = range(start, min(size, start + batch_size), _CHUNK_SIZE)
                        for chunk in pool.map(fetch_chunk, offsets):
                            file.write(chunk)
                            digest.update(chunk)
            if digest.hexdigest() != expected_hash:
                raise ReplyError("image_checksum_mismatch", "Image SHA-256 verification failed", stage="fetch")
            os.replace(temp, target)
            temp = None
        finally:
            if temp is not None:
                temp.unlink()
    except OSError as exc:
        raise LocalError("image_write_failed", f"Could not save image: {exc}", stage="write") from exc

    # The verified file is already committed; a stale entry is bounded by the stash limit.
    try:
        _run(instance, "drop", _DROP_TIMEOUT, id=image_id)
    except BlcError:
        pass
    return {"path": str(target), "width": width, "height": height, "bytes": size}


def stop_process(instance: _Endpoint, *, pid: int, force: bool, timeout: float) -> None:
    """Exit Blender if it is ``pid`` and has no unsaved changes (unless forced).

    On success Blender exits without replying, so the caller sees a ReplyError.
    """
    _run(instance, "stop", timeout, pid=pid, force=force)
