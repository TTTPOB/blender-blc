import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from blc import launch, state
from blc.config import Instance
from blc.errors import BlenderError, ConfigError, LocalError, ReplyError


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("BLC_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DSH_SESSION_ID", "launch-test")


def _unexpected_spawn(*args, **kwargs):
    pytest.fail("Unexpected launch")


def test_start_without_launch(refused_port, monkeypatch):
    monkeypatch.setattr(launch.subprocess, "Popen", _unexpected_spawn)
    with pytest.raises(ConfigError) as err:
        launch.start(Instance("bg", "127.0.0.1", refused_port, None))
    assert err.value.code == "no_launch"


def test_start_refuses_occupied_port(fake_blender, monkeypatch):
    monkeypatch.setattr(launch.subprocess, "Popen", _unexpected_spawn)
    instance = Instance("bg", fake_blender.host, fake_blender.port, (sys.executable,))
    with pytest.raises(ConfigError) as err:
        launch.start(instance)
    assert err.value.code == "port_in_use"


@pytest.mark.parametrize("silent_port", [False, True])
def test_start_reports_early_exit(refused_port, monkeypatch, silent_port):
    if silent_port:
        def probe_timeout(*args, **kwargs):
            raise TimeoutError

        monkeypatch.setattr(launch.socket, "create_connection", probe_timeout)
    instance = Instance("bg", "127.0.0.1", refused_port, (sys.executable, "-c", "raise SystemExit(17)"))
    with pytest.raises(LocalError) as err:
        launch.start(instance, timeout=5)
    assert err.value.code == "launch_exited"
    assert err.value.details["returncode"] == 17
    assert state.get_started(instance.name) is None


def test_start_timeout_leaves_process_running(refused_port, monkeypatch):
    fake_process = SimpleNamespace(pid=101, poll=lambda: None)
    monkeypatch.setattr(launch.subprocess, "Popen", lambda *args, **kwargs: fake_process)
    instance = Instance("bg", "127.0.0.1", refused_port, (sys.executable,))
    with pytest.raises(LocalError) as err:
        launch.start(instance, timeout=0.02)
    assert err.value.code == "launch_timeout"
    assert err.value.details["pid"] == fake_process.pid
    assert state.get_started(instance.name) is None


_FAKE_PROCESS = """
import json, os, socket, sys
with socket.socket() as server:
    server.bind(('127.0.0.1', int(sys.argv[1])))
    server.listen()
    requests = 0
    while True:
        peer, _ = server.accept()
        with peer, peer.makefile('rb') as stream:
            data = bytearray()
            while chunk := stream.read(1):
                if chunk == b'\\0':
                    break
                data.extend(chunk)
            if not data:
                continue
            requests += 1
            if requests == 1:
                continue  # TCP is reachable, but info is not ready yet.
            if requests > 3:  # Requests 2 and 3 are startup and shutdown info.
                exec(json.loads(data)['code'])
            result = dict(pid=int(sys.argv[2]), version='fake', background=True, is_dirty=True)
            peer.sendall(json.dumps(dict(status='ok', result=result)).encode() + b'\\0')
"""


def test_start_uses_reported_pid_and_force_stops_process(monkeypatch):
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    # Blender reports its own PID, which differs from Popen's when a launcher is involved.
    reported_pid = 4_000_000
    instance = Instance(
        "bg", "127.0.0.1", port, (sys.executable, "-c", _FAKE_PROCESS, str(port), str(reported_pid)),
    )
    processes = []
    popen = subprocess.Popen

    def track_process(*args, **kwargs):
        process = popen(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(launch.subprocess, "Popen", track_process)
    try:
        result = launch.start(instance, timeout=5)
        (process,) = processes
        assert process.pid != reported_pid
        assert result["pid"] == reported_pid
        record = state.get_started(instance.name)
        assert (record.pid, record.launch, record.host, record.port) == (
            reported_pid, instance.launch, instance.host, instance.port,
        )
        assert record.started_by_session == state.current_session()

        stopped = launch.stop(instance, force=True)
        assert stopped["stopped"] and stopped["pid"] == reported_pid
        assert process.wait(timeout=3) == 0
        assert state.get_started(instance.name) is None
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait()


def _record(instance, *, pid):
    state.record_started(instance.name, pid, instance.launch, instance.host, instance.port)


def _live_instance(server, *, pid=101, dirty=False):
    server.set_handler(lambda request: {"status": "ok", "result": {"pid": pid, "is_dirty": dirty}})
    return Instance("bg", server.host, server.port, (sys.executable,))


def test_stop_without_record_sends_nothing(fake_blender):
    instance = _live_instance(fake_blender)
    with pytest.raises(ConfigError) as err:
        launch.stop(instance)
    assert err.value.code == "not_started_by_blc"
    assert fake_blender.requests == []


def test_stop_refuses_dirty_without_force(fake_blender):
    instance = _live_instance(fake_blender, dirty=True)
    _record(instance, pid=101)
    with pytest.raises(BlenderError) as err:
        launch.stop(instance)
    assert err.value.code == "unsaved_changes"
    assert len(fake_blender.requests) == 1
    assert state.get_started(instance.name) is not None


def test_stop_pid_mismatch_sends_no_exit_even_with_force(fake_blender):
    instance = _live_instance(fake_blender, pid=202)
    _record(instance, pid=101)
    with pytest.raises(ConfigError) as err:
        launch.stop(instance, force=True)
    assert err.value.code == "pid_mismatch"
    assert len(fake_blender.requests) == 1
    assert state.get_started(instance.name) is None


def test_stop_clears_record_if_already_gone(refused_port):
    instance = Instance("bg", "127.0.0.1", refused_port, (sys.executable,))
    _record(instance, pid=101)
    result = launch.stop(instance)
    assert result["already_stopped"] and result["stopped"]
    assert state.get_started(instance.name) is None


def test_stop_accepts_reset_if_port_closes(fake_blender, monkeypatch):
    instance = _live_instance(fake_blender)
    _record(instance, pid=101)

    def reset(host, port, code, **kwargs):
        fake_blender.close()
        try:
            raise ConnectionResetError
        except ConnectionResetError as exc:
            raise ReplyError("receive_failed", "reset", stage="receive") from exc

    monkeypatch.setattr(launch, "transport", SimpleNamespace(execute=reset))
    assert launch.stop(instance)["stopped"]
    assert state.get_started(instance.name) is None


def test_stop_rejects_normal_reply(fake_blender):
    instance = _live_instance(fake_blender)
    _record(instance, pid=101)
    with pytest.raises(LocalError) as err:
        launch.stop(instance)
    assert err.value.code == "exit_not_observed"
    assert state.get_started(instance.name) is not None


def test_stop_keeps_record_if_still_listening(fake_blender, monkeypatch):
    instance = _live_instance(fake_blender)
    _record(instance, pid=101)
    fake_blender.set_handler(lambda request: (
        {"status": "ok", "result": {"pid": 101, "is_dirty": False}} if len(fake_blender.requests) == 1 else None
    ))
    monkeypatch.setattr(launch, "_STOP_TIMEOUT", 0.05)
    with pytest.raises(LocalError) as err:
        launch.stop(instance)
    assert err.value.code == "still_listening"
    assert state.get_started(instance.name) is not None
