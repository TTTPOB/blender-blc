import json
import socket
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from tests.fake_blender import FakeBlender, execute_request


@pytest.fixture
def fake_blender():
    server = FakeBlender()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture
def snippet_server(fake_blender):
    fake_blender.set_handler(execute_request)
    yield fake_blender
    sys.modules.pop("_blc_result_stash", None)


@pytest.fixture
def refused_port():
    """Reserve a loopback port without listening on it."""
    with socket.socket() as sock:
        sock.bind((FakeBlender.host, 0))
        yield sock.getsockname()[1]

@pytest.fixture(autouse=True)
def no_state_broker(monkeypatch):
    monkeypatch.delenv("DSH_SQLITE_BROKER", raising=False)


@pytest.fixture
def fake_broker(tmp_path, monkeypatch):
    @contextmanager
    def serve(db_path, *, error=None):
        address = tmp_path / "broker.sock"
        monkeypatch.setenv("DSH_SQLITE_BROKER", str(address))
        before = []
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.settimeout(3)
            listener.bind(str(address))
            listener.listen()

            def handle():
                connection, _ = listener.accept()
                with connection, connection.makefile("rb") as reader:
                    connection.settimeout(3)
                    request = json.loads(reader.readline())
                    assert Path(request["db"]) == db_path.absolute()
                    before.append(db_path.read_bytes() if db_path.exists() else None)
                    if error is None:
                        db_path.parent.mkdir(parents=True, exist_ok=True)
                        with closing(sqlite3.connect(db_path)) as db, db:
                            db.execute("BEGIN IMMEDIATE")
                            for statement in request["statements"]:
                                db.execute(statement["sql"], statement.get("params", []))
                        reply = {"ok": True}
                    else:
                        reply = {"ok": False, "error": error}
                    connection.sendall((json.dumps(reply) + "\n").encode("utf-8"))

            with ThreadPoolExecutor(max_workers=1) as executor:
                handled = executor.submit(handle)
                yield address, before
                handled.result()
        address.unlink()

    return serve
