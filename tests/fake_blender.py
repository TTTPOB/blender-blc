"""Small loopback Blender server shared by transport and CLI tests."""

import ast
import io
import json
import select
import socket
import traceback
from collections.abc import Callable, Iterable
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from threading import Event, Thread


def frame(reply: dict) -> bytes:
    return json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\0"


def snippet_params(request: dict) -> dict:
    code = request["code"]
    if not code.startswith("import json\n_BLC = json.loads("):
        return {}
    assignment = ast.parse(code.splitlines()[1]).body[0]
    return json.loads(ast.literal_eval(assignment.value.args[0]))


def execute_request(request: dict, *, code: str | None = None) -> dict:
    """Run a bpy-free request with the add-on's namespace and reply envelope."""
    namespace = {"result": {}}
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            exec(request["code"] if code is None else code, namespace)
            check = namespace.get("check_is_finished")
            result = check() if callable(check) else namespace["result"]
        except Exception:
            response = {"status": "error", "message": traceback.format_exc()}
        else:
            if not isinstance(result, dict):
                response = {"status": "error", "message": "The result must be a dict"}
            elif request["strict_json"]:
                try:
                    json.dumps(result)
                except (TypeError, ValueError) as exc:
                    response = {"status": "error", "message": f"The result is not JSON-serializable: {exc}"}
                else:
                    response = {"status": "ok", "result": result}
            else:
                response = {"status": "ok", "result": json.loads(json.dumps(result, default=repr))}
    return response | {"stdout": out.getvalue(), "stderr": err.getvalue()}


@dataclass(frozen=True)
class Response:
    """Send raw chunks with optional waits before the first and between chunks."""

    chunks: Iterable[bytes] = ()
    delay: float = 0
    chunk_delay: float = 0


Handler = Callable[[dict], dict | bytes | Response | None]


class FakeBlender:
    """One request per connection; a handler can return a dict, bytes or actions."""

    host = "127.0.0.1"

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self._handler: Handler = lambda request: {"status": "ok", "result": {}}
        self._stop = Event()
        self._listener = socket.socket()
        self._listener.bind((self.host, 0))
        self._listener.listen()
        self._listener.settimeout(0.05)
        self.port = self._listener.getsockname()[1]
        self._thread = Thread(target=self._serve, name="fake-blender")
        self._thread.start()

    def set_handler(self, handler: Handler) -> None:
        self._handler = handler

    def peer_is_open(self) -> bool:
        """Check whether the client is still open for writing, from a handler."""
        readable, _, _ = select.select([self._peer], [], [], 0.05)
        return not readable or bool(self._peer.recv(1, socket.MSG_PEEK))

    def stop_listening(self) -> None:
        """From inside a handler: close the port, like a process that exits."""
        self._stop.set()
        self._listener.close()

    def close(self) -> None:
        self._stop.set()
        self._thread.join()
        self._listener.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                peer, _ = self._listener.accept()
            except TimeoutError:
                continue
            with peer:
                peer.settimeout(2)
                self._peer = peer
                self._handle(peer)

    def _handle(self, peer: socket.socket) -> None:
        payload = bytearray()
        while True:
            try:
                chunk = peer.recv(65536)
            except (ConnectionResetError, TimeoutError):
                return
            if not chunk:
                return
            prefix, sep, _ = chunk.partition(b"\0")
            payload.extend(prefix)
            if sep:
                break

        request = json.loads(payload.decode("utf-8"))
        self.requests.append(request)
        response = self._handler(request)
        if response is None:
            return
        if isinstance(response, dict):
            response = frame(response)
        if isinstance(response, bytes):
            response = Response((response,))
        if self._stop.wait(response.delay):
            return
        for index, chunk in enumerate(response.chunks):
            if index and self._stop.wait(response.chunk_delay):
                return
            try:
                peer.sendall(chunk)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                return
