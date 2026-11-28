import multiprocessing
import os
import time
from types import SimpleNamespace

import pytest

from blc import state
from blc.config import load_config
from blc.errors import ConfigError
from blc.paths import state_db_path
from blc.selection import use_instance


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("BLC_STATE_DIR", str(tmp_path / "local state"))


def _use_worker(name, config_path, barrier):
    os.environ["DSH_SESSION_ID"] = name
    config = load_config(config_path)
    barrier.wait(timeout=10)
    use_instance(config, name)


def test_concurrent_first_use(tmp_path):
    path = tmp_path / "instances.toml"
    path.write_text('''
[instances.alpha]
host = "first.test"
port = 11321
[instances.beta]
host = "second.test"
port = 11322
''', encoding="utf-8")
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(2)
    names = ["alpha", "beta"]
    workers = [ctx.Process(target=_use_worker, args=(name, path, barrier)) for name in names]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=15)
            assert worker.exitcode == 0
        assert [state.get_session_instance(("dsh", name)) for name in names] == names
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.kill()
                worker.join()


def test_prune_by_harness_and_keep_recent_updates(monkeypatch):
    monkeypatch.setattr(state, "MAX_SESSIONS_PER_HARNESS", 2)
    timestamps = iter(range(200, 206))
    monkeypatch.setattr(state, "time", SimpleNamespace(time=lambda: next(timestamps)))
    state.set_session_instance(("dsh", "A"), "old")
    state.set_session_instance(("dsh", "B"), "discard")
    state.set_session_instance(("other", "A"), "separate")
    state.set_session_instance(("other", "B"), "keep")
    state.set_session_instance(("dsh", "A"), "updated")
    state.set_session_instance(("dsh", "C"), "new")
    assert state.get_session_instance(("dsh", "A")) == "updated"
    assert state.get_session_instance(("dsh", "B")) is None
    assert state.get_session_instance(("dsh", "C")) == "new"
    assert state.get_session_instance(("other", "A")) == "separate"
    assert state.get_session_instance(("other", "B")) == "keep"


def test_reads_do_not_create_database():
    assert state.get_session_instance(("dsh", "absent")) is None
    assert state.get_started("absent") is None
    state.clear_started("absent")
    assert not state_db_path().parent.exists()


def test_started_record_round_trip():
    launch = ("/path with spaces/blender", "--background", "场景.blend")
    session = ("dsh", "session-123")
    before = time.time()
    state.record_started("gui", 1234, launch, "box.test", 10313, session)
    state.record_started("other", 2345, launch, "other.test", 10314)
    record = state.get_started("gui")
    assert (record.instance, record.pid, record.launch, record.host, record.port) == (
        "gui", 1234, launch, "box.test", 10313,
    )
    assert record.started_by_session == session
    assert before <= record.started_at <= time.time()
    state.record_started("gui", 5678, launch, "box.test", 10313)
    assert state.get_started("gui").pid == 5678
    assert state.get_started("gui").started_by_session is None
    state.clear_started("gui")
    state.clear_started("gui")
    assert state.get_started("gui") is None
    assert state.get_started("other").pid == 2345


def test_corrupt_database_is_session_error():
    path = state_db_path()
    path.parent.mkdir()
    path.write_text("not a database", encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        state.get_session_instance(("dsh", "x"))
    assert error.value.stage == "session"
    assert path.read_text(encoding="utf-8") == "not a database"


def test_cannot_create_database_is_session_error():
    path = state_db_path()
    path.mkdir(parents=True)
    with pytest.raises(ConfigError) as error:
        state.set_session_instance(("dsh", "x"), "gui")
    assert error.value.stage == "session"
