import socket

import pytest

from blc.errors import BlenderError, ConnectError, ReplyError, ReplyTimeout
from blc.transport import execute
from tests.fake_blender import FakeBlender, Response, frame


def run(server, *, code="result = {}", strict_json=True, read_timeout=2):
    return execute(
        server.host, server.port, code, strict_json=strict_json, read_timeout=read_timeout
    )


def test_many_reply_chunks(fake_blender):
    result = {"label": "茶🍵" * 3}
    payload = frame({"status": "ok", "result": result})[:-1]
    # Include split UTF-8 code points, then bytes after the frame terminator.
    chunks = tuple(payload[i:i + 2] for i in range(0, len(payload), 2))
    fake_blender.set_handler(lambda _: Response((*chunks, b"\0ignored"), chunk_delay=0.005))

    reply = run(fake_blender)

    assert reply.result == result
    assert reply.stdout == reply.stderr == ""


def test_large_reply(fake_blender):
    result = {"data": "x" * (5 * 1024**2)}
    fake_blender.set_handler(lambda _: {"status": "ok", "result": result})

    assert run(fake_blender, read_timeout=5).result == result


def test_unterminated_reply(fake_blender):
    payload = frame({"status": "ok", "result": {"data": "茶"}})[:-1]
    fake_blender.set_handler(lambda _: payload)

    with pytest.raises(ReplyError) as exc:
        run(fake_blender)

    assert exc.value.exit_code == 6
    assert str(len(payload)) in exc.value.message


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(b'{"status":"ok","result":{"x":"\xff"}}\0', id="bad-utf8"),
        pytest.param(b"{broken\0", id="bad-json"),
        pytest.param(b"[]\0", id="non-object"),
        pytest.param({"result": {}}, id="status-missing"),
        pytest.param({"status": True, "result": {}}, id="status-invalid"),
        pytest.param({"status": "ok"}, id="result-missing"),
        pytest.param({"status": "ok", "result": []}, id="result-invalid"),
        pytest.param({"status": "error"}, id="message-missing"),
        pytest.param({"status": "error", "message": []}, id="message-invalid"),
        pytest.param({"status": "ok", "result": {}, "stdout": 42}, id="stdout-invalid"),
    ],
)
def test_malformed_reply(fake_blender, response):
    fake_blender.set_handler(lambda _: response)

    with pytest.raises(ReplyError):
        run(fake_blender)


@pytest.mark.parametrize("streams", [{}, {"stdout": "输出\n", "stderr": "警告\n"}])
def test_blender_error_preserves_details(fake_blender, streams):
    message = "无法完成操作"
    fake_blender.set_handler(lambda _: {"status": "error", "message": message, **streams})

    with pytest.raises(BlenderError) as exc:
        run(fake_blender)

    assert exc.value.stage == "execute"
    assert exc.value.message == message
    assert exc.value.details == {"message": message, **streams}


def test_success_preserves_streams(fake_blender):
    stdout, stderr = "输出\n", "警告\n"
    fake_blender.set_handler(
        lambda _: {"status": "ok", "result": {}, "stdout": stdout, "stderr": stderr}
    )

    reply = run(fake_blender)

    assert (reply.stdout, reply.stderr) == (stdout, stderr)


def test_no_reply_times_out_without_resending(fake_blender):
    fake_blender.set_handler(lambda _: Response(delay=0.25))

    with pytest.raises(ReplyTimeout) as exc:
        run(fake_blender, read_timeout=0.15)

    assert exc.value.exit_code == 4
    assert exc.value.stage == "receive"
    assert len(fake_blender.requests) == 1


def test_send_timeout_reports_unknown_outcome_without_resending(fake_blender, monkeypatch):
    sends = []

    def blocked_send(sock, data):
        sends.append(data)
        raise TimeoutError

    # Force sendall to time out after a real connection without relying on OS buffer sizes.
    monkeypatch.setattr(socket.socket, "sendall", blocked_send)
    with pytest.raises(ReplyTimeout) as exc:
        run(fake_blender)

    assert (exc.value.exit_code, exc.value.code, exc.value.stage) == (4, "send_timeout", "send")
    assert len(sends) == 1
    assert not fake_blender.requests


def test_reply_deadline_is_not_renewed_per_chunk(fake_blender):
    payload = frame({"status": "ok", "result": {"label": "tea"}})
    chunks = [payload[i:i + 3] for i in range(0, len(payload), 3)]
    fake_blender.set_handler(lambda _: Response(chunks, chunk_delay=0.04))

    with pytest.raises(ReplyTimeout):
        run(fake_blender, read_timeout=0.2)


def test_connection_refused(refused_port):
    with pytest.raises(ConnectError) as exc:
        execute(FakeBlender.host, refused_port, "result = {}", strict_json=True, read_timeout=2)

    assert exc.value.exit_code == 3
    assert exc.value.stage == "connect"


def test_client_leaves_write_side_open(fake_blender):
    fake_blender.set_handler(
        lambda _: {"status": "ok", "result": {"peer_open": fake_blender.peer_is_open()}}
    )

    assert run(fake_blender).result["peer_open"]


@pytest.mark.parametrize("strict_json", [True, False])
def test_request_framing_and_types(fake_blender, strict_json):
    code = "result = {'表情': '🐈', 'nul': '\0'}"

    run(fake_blender, code=code, strict_json=strict_json)

    (request,) = fake_blender.requests
    assert request["type"] == "execute"
    assert request["code"] == code
    assert request["strict_json"] is strict_json

def test_non_finite_numbers_are_rejected(fake_blender):
    fake_blender.set_handler(lambda _: b'{"status": "ok", "result": {"x": NaN}}\0')

    with pytest.raises(ReplyError) as exc:
        run(fake_blender)

    assert exc.value.code == "reply_non_finite"
