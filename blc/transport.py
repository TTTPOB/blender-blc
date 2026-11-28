"""One Blender execution per TCP connection, without retries.

Stable error codes:
- Connect: dns, connect_refused, connect_timeout, connect_failed.
- Send: send_timeout, send_failed.
- Receive: reply_timeout, reply_truncated, reply_malformed, reply_non_finite, receive_failed.
- Blender: blender_error.
"""

import json
import socket
import time
from dataclasses import dataclass

from blc.errors import BlenderError, ConnectError, ReplyError, ReplyTimeout


@dataclass(frozen=True)
class Reply:
    result: dict
    stdout: str
    stderr: str


def execute(
    host: str,
    port: int,
    code: str,
    *,
    strict_json: bool,
    read_timeout: float,
    connect_timeout: float = 3.0,
) -> Reply:
    """Use connect_timeout for connect and send; read_timeout starts after send."""
    request = json.dumps(
        {"type": "execute", "code": code, "strict_json": strict_json},
        ensure_ascii=False,
    ).encode("utf-8") + b"\0"

    try:
        sock = socket.create_connection((host, port), timeout=connect_timeout)
    except OSError as exc:
        if isinstance(exc, socket.gaierror):
            slug = "dns"
        elif isinstance(exc, ConnectionRefusedError):
            slug = "connect_refused"
        elif isinstance(exc, TimeoutError):
            slug = "connect_timeout"
        else:
            slug = "connect_failed"
        raise ConnectError(
            slug, f"Could not connect to {host}:{port}: {exc}. Not executed.", stage="connect"
        ) from exc

    with sock:
        # Keep the write side open: Blender's deferred poller checks MSG_PEEK.
        try:
            sock.sendall(request)
        except TimeoutError as exc:
            raise ReplyTimeout(
                "send_timeout", "Timed out sending request; execution outcome is unknown.",
                stage="send",
            ) from exc
        except OSError as exc:
            raise ReplyError(
                "send_failed", f"Could not send request: {exc}; execution outcome is unknown.",
                stage="send",
            ) from exc
        payload = _receive(sock, time.monotonic() + read_timeout)

    return _parse_reply(payload)


def _receive(sock: socket.socket, deadline: float) -> bytearray:
    payload = bytearray()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            sock.settimeout(remaining)
            chunk = sock.recv(64 * 1024)
            if not chunk:
                raise ReplyError(
                    "reply_truncated",
                    f"Reply truncated after {len(payload)} bytes; execution outcome is unknown.",
                    stage="receive",
                )
            end = chunk.find(b"\0")
            if end != -1:
                payload.extend(chunk[:end])
                return payload
            payload.extend(chunk)
    except TimeoutError as exc:
        raise ReplyTimeout(
            "reply_timeout", "Timed out waiting for the complete reply; execution outcome is unknown.",
            stage="receive",
        ) from exc
    except OSError as exc:
        raise ReplyError(
            "receive_failed", f"Could not read reply: {exc}; execution outcome is unknown.",
            stage="receive",
        ) from exc


def reject_non_finite(name: str) -> None:
    raise ReplyError(
        "reply_non_finite",
        f"Blender's reply contains {name}, which JSON cannot carry; the code did run. "
        "Convert such values (for example to None or str) before putting them in result.",
        stage="receive",
    )


def _parse_reply(payload: bytearray) -> Reply:
    try:
        reply = json.loads(payload.decode("utf-8"), parse_constant=reject_non_finite)
    except ValueError as exc:
        raise _malformed("expected UTF-8 JSON") from exc

    if not isinstance(reply, dict):
        raise _malformed("expected an object")
    streams = {name: reply[name] for name in ("stdout", "stderr") if name in reply}
    if not all(isinstance(value, str) for value in streams.values()):
        raise _malformed("expected text in stdout and stderr")

    status = reply.get("status")
    if status == "ok":
        result = reply.get("result")
        if not isinstance(result, dict):
            raise _malformed("expected a result object for status ok")
        return Reply(result, streams.get("stdout", ""), streams.get("stderr", ""))
    if status == "error":
        message = reply.get("message")
        if not isinstance(message, str):
            raise _malformed("expected a message string for status error")
        error = BlenderError("blender_error", message, stage="execute", **streams)
        error.details["message"] = message
        raise error
    raise _malformed("expected status ok or error")


def _malformed(reason: str) -> ReplyError:
    return ReplyError(
        "reply_malformed", f"Malformed reply envelope ({reason}); execution outcome is unknown.",
        stage="receive",
    )
