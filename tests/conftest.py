import socket
import sys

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
