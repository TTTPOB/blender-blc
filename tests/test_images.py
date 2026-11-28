import ast
import base64
import hashlib
import json
from pathlib import Path
from threading import Event

import pytest

from blc import blender
from blc.errors import BlenderError, ReplyError


def _params(request):
    # Read the loader's assignment without evaluating Blender code.
    assignment = next(node for node in ast.parse(request["code"]).body if isinstance(node, ast.Assign))
    return json.loads(ast.literal_eval(assignment.value.args[0]))


def _ok(**result):
    return {"status": "ok", "result": result}


@pytest.fixture
def image_server(fake_blender, monkeypatch):
    payload = bytes(range(256))
    monkeypatch.setattr(blender, "_CHUNK_SIZE", 100)

    def install(*, checksum=None, close_on=None, drop=None):
        offsets = []

        def handler(request):
            params = _params(request)
            if params["op"] in ("screenshot", "render"):
                return _ok(id="test-image", size=len(payload), width=31, height=17,
                           sha256=hashlib.sha256(payload if checksum is None else checksum).hexdigest())
            if params["op"] == "chunk":
                assert params["id"] == "test-image"
                offset = params["offset"]
                offsets.append(offset)
                if len(offsets) == close_on:
                    return None
                raw = payload[offset:offset + params["size"]]
                return _ok(data=base64.b64encode(raw).decode())
            return _ok() if drop is None else drop()

        fake_blender.set_handler(handler)
        return payload

    return install


def test_fetch_writes_exact_bytes_before_dropping(fake_blender, image_server, tmp_path):
    folder = tmp_path / "有 空格"
    folder.mkdir()
    target = folder / "整窗 截图.png"
    contents_when_dropped = []

    def drop():
        contents_when_dropped.append(target.read_bytes())
        return _ok()

    payload = image_server(drop=drop)
    result = blender.screenshot(fake_blender, max_size=900, out=target, timeout=2)

    assert result == {"path": str(target), "width": 31, "height": 17, "bytes": len(payload)}
    assert target.read_bytes() == payload
    assert contents_when_dropped == [payload]
    params = [_params(request) for request in fake_blender.requests]
    chunks = [p for p in params if p["op"] == "chunk"]
    assert len(chunks) > 1
    assert sum(chunk["size"] for chunk in chunks) == len(payload)
    assert params[0]["max_size"] == 900
    assert all(request["strict_json"] is True for request in fake_blender.requests)
    assert str(target) not in str(params)
    assert list(folder.iterdir()) == [target]


def test_checksum_mismatch_keeps_existing_file_and_stash(fake_blender, image_server, tmp_path):
    target = tmp_path / "existing.png"
    original = b"existing image"
    target.write_bytes(original)
    image_server(checksum=b"different image")

    with pytest.raises(ReplyError) as exc:
        blender.screenshot(fake_blender, out=target, timeout=2)

    assert exc.value.code == "image_checksum_mismatch"
    assert target.read_bytes() == original
    assert list(tmp_path.iterdir()) == [target]
    assert all(_params(req)["op"] != "drop" for req in fake_blender.requests)


def test_parallel_chunks_are_written_in_image_order(fake_blender, image_server, tmp_path, monkeypatch):
    payload = image_server()
    first_can_finish = Event()
    real_run = blender._run

    def run(instance, operation, timeout, **params):
        if operation == "chunk" and params["offset"] == 0:
            assert first_can_finish.wait(timeout=2), "Another chunk should finish before the first starts"
        reply = real_run(instance, operation, timeout, **params)
        if operation == "chunk" and params["offset"] > 0:
            first_can_finish.set()
        return reply

    monkeypatch.setattr(blender, "_run", run)
    target = tmp_path / "out.png"
    blender.screenshot(fake_blender, out=target, timeout=2)

    offsets = [p["offset"] for p in map(_params, fake_blender.requests) if p["op"] == "chunk"]
    assert offsets[0] > 0
    assert target.read_bytes() == payload


def test_connection_closed_mid_fetch_keeps_existing_file_and_stash(
    fake_blender, image_server, tmp_path, monkeypatch,
):
    monkeypatch.setattr(blender, "_FETCH_WORKERS", 3)
    monkeypatch.setattr(blender, "_CHUNK_SIZE", 40)
    target = tmp_path / "existing.png"
    original = b"existing image"
    target.write_bytes(original)
    image_server(close_on=3)

    with pytest.raises(ReplyError) as exc:
        blender.screenshot(fake_blender, out=target, timeout=2)

    assert exc.value.code == "reply_truncated"
    assert target.read_bytes() == original
    assert list(tmp_path.iterdir()) == [target]
    assert [_params(req)["op"] for req in fake_blender.requests] == ["screenshot", "chunk", "chunk", "chunk"]


def test_structured_snippet_error_is_a_blender_error(fake_blender, tmp_path):
    error = {"code": "no_camera_for_test", "message": "The requested camera is unavailable"}
    fake_blender.set_handler(lambda req: _ok(error=error) | {"stdout": "diagnostic"})

    with pytest.raises(BlenderError) as exc:
        blender.render(fake_blender, out=tmp_path / "render.png", timeout=2)

    assert exc.value.code == error["code"]
    assert str(exc.value) == error["message"]
    assert exc.value.details["stdout"] == "diagnostic"
    assert exc.value.exit_code == 1
    assert len(fake_blender.requests) == 1
    assert list(tmp_path.iterdir()) == []


def test_render_default_paths_are_unique_even_when_drop_fails(fake_blender, image_server, tmp_path, monkeypatch):
    monkeypatch.setenv("BLC_CACHE_DIR", str(tmp_path))
    payload = image_server(drop=lambda: None)
    camera = "摄像机 'A' \\ B"
    options = dict(camera=camera, frame=41, resolution=(640, 480), percentage=75, samples=9, engine="eevee")
    paths = [Path(blender.render(fake_blender, **options, timeout=2)["path"]) for _ in range(2)]

    assert paths[0] != paths[1]
    assert all(path.parent == tmp_path / "images" and path.read_bytes() == payload for path in paths)
    params = [_params(request) for request in fake_blender.requests]
    assert [p for p in params if p["op"] == "render"] == [
        {"op": "render", **options, "resolution": [640, 480]},
    ] * 2
    assert sum(p["op"] == "drop" for p in params) == 2
