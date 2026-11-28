import socket

import pytest

from tests.fake_blender import FakeBlender


@pytest.fixture
def fake_blender():
    server = FakeBlender()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture
def refused_port():
    """Reserve a loopback port without listening on it."""
    with socket.socket() as sock:
        sock.bind((FakeBlender.host, 0))
        yield sock.getsockname()[1]
