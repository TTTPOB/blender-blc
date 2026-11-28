"""Run the real render snippet against a minimal fake ``bpy`` in a background instance."""

import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from blc import blender
from blc.errors import BlenderError

ENGINES = ("BLENDER_EEVEE", "BLENDER_WORKBENCH", "CYCLES", "LUXCORE")
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" + struct.pack(">II", 4, 3) + bytes(32)


class RenderSettings:
    def __init__(self):
        self._engine = "CYCLES"
        self.engine_writes = []
        self.use_multiview = False
        self.filepath = ""
        self.image_settings = SimpleNamespace(file_format="PNG")

    @property
    def engine(self):
        return self._engine

    @engine.setter
    def engine(self, value):
        # Blender rejects unknown ids before changing anything.
        if value not in ENGINES:
            raise TypeError(f'enum "{value}" not found in {ENGINES}')
        self.engine_writes.append(value)
        self._engine = value


@pytest.fixture
def scene(snippet_server, monkeypatch):
    camera = SimpleNamespace(type="CAMERA")
    samples = SimpleNamespace(hard_min=1, hard_max=16777216)
    scene = SimpleNamespace(
        render=RenderSettings(), camera=camera, objects={"Camera": camera},
        frame_current=1, frame_subframe=0.0,
        cycles=SimpleNamespace(samples=16, bl_rna=SimpleNamespace(properties={"samples": samples})),
        rendered_with=[],
    )

    def render_op(mode, write_still):
        scene.rendered_with.append(scene.render.engine)
        Path(scene.render.filepath).write_bytes(PNG)
        return {"FINISHED"}

    bpy = SimpleNamespace(
        app=SimpleNamespace(background=True, version=(5, 2, 1), is_job_running=lambda kind: False),
        context=SimpleNamespace(scene=scene),
        ops=SimpleNamespace(render=SimpleNamespace(render=render_op)),
    )
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    return scene


def test_add_on_engine_renders_and_is_restored(fake_blender, scene, tmp_path):
    blender.render(fake_blender, engine="LUXCORE", out=tmp_path / "out.png", timeout=2)
    assert scene.rendered_with == ["LUXCORE"]
    assert scene.render.engine_writes == ["LUXCORE", "CYCLES"]
    assert (tmp_path / "out.png").read_bytes() == PNG


def test_current_engine_is_not_set_again(fake_blender, scene, tmp_path):
    blender.render(fake_blender, engine="cycles", out=tmp_path / "out.png", timeout=2)
    assert scene.rendered_with == ["CYCLES"]
    assert scene.render.engine_writes == []


@pytest.mark.parametrize(("options", "code"), [
    ({"engine": "luxcore"}, "invalid_engine"),
    ({"engine": "LUXCORE", "samples": 8}, "invalid_samples"),
])
def test_rejected_engine_options_do_not_render_or_change_engine(fake_blender, scene, tmp_path, options, code):
    with pytest.raises(BlenderError) as err:
        blender.render(fake_blender, **options, out=tmp_path / "out.png", timeout=2)
    assert err.value.code == code
    assert scene.rendered_with == []
    assert scene.render.engine == "CYCLES" and scene.render.engine_writes == []
