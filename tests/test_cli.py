import os
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
from threading import Barrier

import pytest

from blc import blender, cli, launch, state
from blc.errors import ReplyError, ReplyTimeout
from tests.fake_blender import Response


@pytest.fixture(autouse=True)
def cli_env(monkeypatch, tmp_path):
    for name in ("CONFIG", "STATE", "CACHE"):
        monkeypatch.setenv(f"BLC_{name}_DIR", str(tmp_path / name.lower()))
    for name in ("BLC_INSTANCE", "DSH_SESSION_ID"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path / "config" / "config.toml"


@pytest.fixture
def configure(cli_env):
    def write(**instances):
        sections = []
        for name, (port, *launch_args) in instances.items():
            section = f'[instances.{name}]\nhost = "127.0.0.1"\nport = {port}\n'
            if launch_args:
                section += f"launch = {json.dumps(launch_args)}\n"
            sections.append(section)
        cli_env.parent.mkdir(exist_ok=True)
        cli_env.write_text("\n".join(sections), encoding="utf-8")
    return write


@pytest.fixture
def run(capsys):
    def invoke(*args, status=0, instance=None, source=None):
        assert cli.main(list(args)) == status
        out, err = capsys.readouterr()
        payload = decode_output(out, err, status)
        assert (payload["instance"], payload["instance_source"]) == (instance, source)
        return payload
    return invoke


def decode_output(out, err, status):
    stream, other = (err, out) if status else (out, err)
    assert other == ""
    assert stream.endswith("\n") and stream.count("\n") == 1
    payload = json.loads(stream)
    if status:
        assert all(payload[key] for key in ("code", "stage", "message"))
    return payload


@pytest.mark.parametrize("method", ["-c", "--file", "--stdin"])
def test_exec_utf8_sources(run, configure, fake_blender, tmp_path, monkeypatch, method):
    configure(gui=(fake_blender.port,))
    text = "result = {'字': 42}\r\nprint('✓')\r\n"
    result = {"字": 42}
    fake_blender.set_handler(lambda request: {
        "status": "ok", "result": result, "stdout": "✓\n", "stderr": "note\n",
    })
    if method == "-c":
        args = [method, text]
    elif method == "--file":
        file = tmp_path / "测试 scene.py"
        file.write_bytes(text.encode("utf-8"))
        args = [method, str(file)]
    else:
        # The locale's input encoding must not control how source is decoded.
        stream = io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="ascii")
        monkeypatch.setattr(sys, "stdin", stream)
        args = [method]

    strict = method == "--file"
    payload = run("-i", "gui", "exec", *args, *(["--strict-json"] if strict else []), instance="gui", source="flag")
    assert payload["result"] == result
    assert payload["stdout"] == "✓\n" and payload["stderr"] == "note\n"
    assert fake_blender.requests == [{"type": "execute", "code": text.replace("\r\n", "\n"), "strict_json": strict}]


def test_exec_blender_error(run, configure, fake_blender, monkeypatch):
    configure(bg=(fake_blender.port,))
    monkeypatch.setenv("BLC_INSTANCE", "bg")
    response = {"status": "error", "message": "演算失败", "stdout": "out\n", "stderr": "err\n"}
    fake_blender.set_handler(lambda request: response)
    payload = run("exec", "-c", "raise ValueError()", status=1, instance="bg", source="env")
    for field in ("message", "stdout", "stderr"):
        assert payload[field] == response[field]


@pytest.mark.parametrize("args", [
    (), ("config", "unknown"), ("setup", "skill", "unknown"), ("exec",),
    ("exec", "-c", "pass", "--stdin"), ("exec", "-c", "pass", "-i", "gui"),
    ("render", "--resolution", "640X480"), ("render", "--resolution", "0x480"),
    ("render", "--resolution", "640 x480"), ("see", "--timeout", "nan"),
])
def test_usage_errors_are_json(run, args):
    assert run(*args, status=2)["stage"] == "arguments"


@pytest.mark.parametrize("method", ["missing_file", "invalid_file", "invalid_stdin"])
def test_exec_unreadable_source(run, configure, fake_blender, tmp_path, monkeypatch, method):
    configure(gui=(fake_blender.port,))
    if method == "invalid_stdin":
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"\xff")))
        args = ["--stdin"]
    else:
        file = tmp_path / "script.py"
        if method == "invalid_file":
            file.write_bytes(b"\xff")
        args = ["--file", str(file)]
    run("exec", *args, status=7, instance="gui", source="only")
    assert not fake_blender.requests


def test_exec_timeout_does_not_retry(run, configure, fake_blender):
    configure(gui=(fake_blender.port,))
    def wait_for_timeout(request):
        while fake_blender.peer_is_open():
            pass
        return None

    fake_blender.set_handler(wait_for_timeout)
    run("exec", "-c", "pass", "--timeout", "0.15", status=4, instance="gui", source="only")
    assert len(fake_blender.requests) == 1


def blender_info(**overrides):
    return {
        "version": "5.2.1", "version_tuple": [5, 2, 1], "background": True,
        "language": "zh_HANS", "online_access": False, "pid": 1234,
        "is_dirty": False, "filepath": "", **overrides,
    }


def test_doctor_reports_observed_info_from_one_request(run, configure, fake_blender):
    configure(bg=(fake_blender.port,))
    info = blender_info()
    fake_blender.set_handler(lambda request: {"status": "ok", "result": info})
    payload = run("doctor", instance="bg", source="only")
    assert len(fake_blender.requests) == 1
    assert [step["name"] for step in payload["steps"]] == [
        "config", "selection", "connect", "reply", "blender_version", "mode", "ui_language", "online_access",
    ]
    assert all(step["status"] == "ok" for step in payload["steps"])
    values = {step["name"]: step["value"] for step in payload["steps"]}
    assert (values["blender_version"], values["mode"], values["ui_language"], values["online_access"]) == (
        info["version"], "background", info["language"], info["online_access"],
    )


@pytest.mark.parametrize("fail_at, status", [("config", 5), ("selection", 5), ("connect", 3), ("reply", 6)])
def test_doctor_failure_stops_at_observed_step(run, configure, cli_env, fake_blender, refused_port, fail_at, status):
    if fail_at == "config":
        cli_env.parent.mkdir()
        cli_env.write_text("invalid toml", encoding="utf-8")
    else:
        configure(gui=(refused_port if fail_at == "connect" else fake_blender.port,))
    args = ("-i", "unknown") if fail_at == "selection" else ()
    target = {"config": (None, None), "selection": ("unknown", "flag")}.get(fail_at, ("gui", "only"))
    fake_blender.set_handler(lambda request: b'{"status":"ok"')
    payload = run(*args, "doctor", status=status, instance=target[0], source=target[1])
    before, after = [], []
    for step in payload["steps"]:
        if step["name"] == fail_at:
            assert step["status"] == "failed"
            assert step["error"] == {key: payload[key] for key in ("code", "stage", "message")}
            break
        before.append(step["status"])
    else:
        pytest.fail(f"Missing failed step: {fail_at}")
    for step in payload["steps"][len(before) + 1:]:
        assert "value" not in step
        after.append(step["status"])
    assert before == ["ok"] * ["config", "selection", "connect", "reply"].index(fail_at)
    assert len(payload["steps"]) == 8 and all(status == "not_run" for status in after)
    assert len(fake_blender.requests) == int(fail_at == "reply")


def test_instances_reports_unreachable_separately_from_no_reply(run, configure, fake_blender, refused_port):
    configure(bg=(fake_blender.port, "blender", "-b"), gui=(refused_port,))
    state.record_started("bg", 42, ("blender", "-b"), fake_blender.host, fake_blender.port)
    fake_blender.set_handler(lambda request: Response(delay=10))
    payload = run("instances")
    assert payload["selected"] is None and payload["selection_error"]["message"]
    assert {row["name"]: row for row in payload["instances"]} == {
        "bg": {"name": "bg", "host": fake_blender.host, "port": fake_blender.port, "has_launch": True,
               "started": True, "status": "no_reply"},
        "gui": {"name": "gui", "host": fake_blender.host, "port": refused_port, "has_launch": False,
                "started": False, "status": "unreachable"},
    }


def test_instances_probes_in_parallel_and_reports_selection(run, configure, monkeypatch):
    configure(bg=(5001,), gui=(5002,), other=(5003,))
    barrier = Barrier(3)
    info = blender_info()

    def probe(instance, *, timeout):
        barrier.wait(timeout=2)
        if instance.name == "gui":
            raise ReplyTimeout("reply_timeout", "Busy", stage="receive")
        if instance.name == "other":
            raise ReplyError("custom_failure", "Invalid reply", stage="receive")
        return info

    monkeypatch.setattr(blender, "info", probe)
    payload = run("--instance", "bg", "instances")
    assert (payload["selected"], payload["selected_source"]) == ("bg", "flag")
    rows = {row["name"]: row for row in payload["instances"]}
    assert rows["bg"]["status"] == "ok"
    assert all(rows["bg"][key] == info[key] for key in ("version", "background", "pid"))
    assert rows["gui"]["status"] == "no_reply"
    assert (rows["other"]["status"], rows["other"]["code"]) == ("error", "custom_failure")


def test_instances_uses_implicit_local_without_writing_config(run, cli_env, monkeypatch):
    seen = []

    def probe(instance, *, timeout):
        seen.append(instance.name)
        return blender_info()

    monkeypatch.setattr(blender, "info", probe)
    payload = run("instances")
    assert seen == [payload["selected"]] == [payload["instances"][0]["name"]]
    assert payload["selected_source"] == "implicit"
    assert not cli_env.exists()


def test_use_requires_a_session_then_updates_selection(run, configure, fake_blender, refused_port, monkeypatch):
    configure(gui=(fake_blender.port,), bg=(refused_port,))
    run("use", "gui", status=5, instance="gui", source="session")
    monkeypatch.setenv("DSH_SESSION_ID", "session-1")
    run("use", "gui", instance="gui", source="session")
    assert not fake_blender.requests
    run("exec", "-c", "pass", instance="gui", source="session")
    assert len(fake_blender.requests) == 1


def test_config_path_and_setup_ignore_invalid_config(run, cli_env, tmp_path):
    assert Path(run("config", "path")["path"]) == cli_env
    assert not run("config", "path")["exists"]
    cli_env.parent.mkdir()
    cli_env.write_text("invalid toml", encoding="utf-8")
    assert run("-i", "unknown", "config", "path")["exists"]
    dest = tmp_path / "my skill"
    dest.mkdir()
    (dest / "notes.txt").touch()
    payload = run("-i", "unknown", "setup", "skill", "claude-code", "--dest", str(dest), "--force")
    assert Path(payload["path"]) == dest and payload["replaced"]
    assert (dest / "SKILL.md").is_file() and not (dest / "notes.txt").exists()


@pytest.mark.parametrize("command, options, function, kwargs", [
    ("see", ["--max-size", "300"], "screenshot", {"max_size": 300}),
    ("render", ["--camera", "Cam", "--resolution", "640x360", "--frame", "24", "--percentage", "50",
                "--samples", "8", "--engine", "cycles"], "render",
     {"camera": "Cam", "resolution": (640, 360), "frame": 24, "percentage": 50, "samples": 8, "engine": "cycles"}),
])
def test_image_command_wiring(run, configure, monkeypatch, tmp_path, command, options, function, kwargs):
    configure(gui=(4321,))
    out = tmp_path / "image.png"
    image = {"path": str(out), "width": 320, "height": 180, "bytes": 1024}

    def fetch(instance, **actual):
        assert instance.name == "gui" and instance.port == 4321
        assert actual == {**kwargs, "out": out, "timeout": 8.5}
        return image

    monkeypatch.setattr(blender, function, fetch)
    payload = run(command, *options, "-o", str(out), "--timeout", "8.5", instance="gui", source="only")
    assert payload == {"instance": "gui", "instance_source": "only", **image}


def test_render_busy_exits_without_fetching_image(run, configure, fake_blender, tmp_path):
    configure(gui=(fake_blender.port,))
    error = {"code": "render_busy", "message": "Blender is already rendering"}
    fake_blender.set_handler(lambda request: {"status": "ok", "result": {"error": error}})

    out = tmp_path / "image.png"
    payload = run("render", "-o", str(out), status=1, instance="gui", source="only")

    assert {key: payload[key] for key in error} == error
    assert payload["stage"] == "execute"
    assert len(fake_blender.requests) == 1
    assert not out.exists()


def test_launch_uses_positional_name_and_passes_force(run, configure, monkeypatch):
    configure(gui=(4321,), bg=(4322, "blender", "-b"))
    calls = []

    def start(instance):
        calls.append(("start", instance.name, instance.launch))
        return {"pid": 42}

    def stop(instance, *, force):
        calls.append(("stop", instance.name, force))
        return {"pid": 42}

    monkeypatch.setattr(launch, "start", start)
    monkeypatch.setattr(launch, "stop", stop)
    run("-i", "gui", "start", "bg", instance="bg", source="argument")
    run("stop", "bg", "--force", instance="bg", source="argument")
    unknown = run("stop", "unknown", status=5, instance="unknown", source="argument")
    flag_error = run("-i", "unknown", "exec", "-c", "pass", status=5, instance="unknown", source="flag")
    for field in ("code", "stage", "message", "instances"):
        assert unknown[field] == flag_error[field]
    assert calls == [("start", "bg", ("blender", "-b")), ("stop", "bg", True)]


def test_interrupt_reports_selected_instance(run, configure, monkeypatch):
    configure(gui=(4321,))

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(blender, "info", interrupt)
    assert run("doctor", status=130, instance="gui", source="only")["code"] == "interrupted"
    with monkeypatch.context() as patch:
        patch.setattr(cli, "_parser", interrupt)
        run("doctor", status=130)
    monkeypatch.setattr(cli.output, "emit_error", interrupt)
    run("exec", status=130)


def test_console_entry_point(configure, fake_blender):
    configure(gui=(fake_blender.port,))
    fake_blender.set_handler(lambda request: {"status": "ok", "result": {"received": request["code"]}})
    executable = shutil.which("blc", path=sysconfig.get_path("scripts"))
    assert executable is not None
    code = "result['ok'] = True"
    completed = subprocess.run([executable, "exec", "--stdin"], input=code.encode("utf-8"),
                               capture_output=True, timeout=10)
    assert completed.returncode == 0
    payload = decode_output(completed.stdout.decode("utf-8"), completed.stderr.decode("utf-8"), 0)
    assert (payload["instance"], payload["instance_source"]) == ("gui", "only")
    assert payload["result"]["received"] == code

    for args in (["--version"], ["render", "--help"]):
        completed = subprocess.run([executable, *args], capture_output=True, text=True, timeout=10)
        assert completed.returncode == 0 and completed.stdout.strip() and completed.stderr == ""
        with pytest.raises(json.JSONDecodeError):
            json.loads(completed.stdout)

def test_output_survives_a_non_utf8_stream_encoding(configure, fake_blender):
    configure(gui=(fake_blender.port,))
    value = "立方体 🧊"
    fake_blender.set_handler(lambda request: {"status": "ok", "result": {"name": value}})
    executable = shutil.which("blc", path=sysconfig.get_path("scripts"))
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    completed = subprocess.run([executable, "exec", "-c", "pass"], capture_output=True, env=env, timeout=10)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["result"]["name"] == value
