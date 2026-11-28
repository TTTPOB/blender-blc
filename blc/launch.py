"""Start configured Blender processes and stop only recorded instances."""

import socket
import subprocess
import sys
import time

from blc import blender, state
from blc.config import Instance
from blc.errors import BlenderError, ConfigError, ConnectError, LocalError, ReplyError, ReplyTimeout

_PROBE_TIMEOUT = 0.25
_POLL_INTERVAL = 0.1
_INFO_TIMEOUT = 3.0
_STOP_TIMEOUT = 10.0


def _accepts_connections(instance: Instance, timeout: float, *, stage: str) -> bool:
    try:
        with socket.create_connection((instance.host, instance.port), timeout=timeout):
            return True
    except (ConnectionRefusedError, TimeoutError):
        # A closed mirrored loopback port can drop SYNs instead of refusing them.
        return False
    except OSError as exc:
        raise LocalError(
            "port_probe_failed", f"Could not check {instance.host}:{instance.port}: {exc}", stage=stage,
        ) from exc


def start(instance: Instance, *, timeout: float = 60) -> dict:
    argv = instance.launch
    if argv is None:
        raise ConfigError("no_launch", f"Instance {instance.name!r} has no launch command", stage="start")
    if _accepts_connections(instance, _PROBE_TIMEOUT, stage="start"):
        raise ConfigError(
            "port_in_use", f"{instance.host}:{instance.port} already accepts connections", stage="start",
        )

    if sys.platform == "win32":
        detach = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        detach = {"start_new_session": True}
    started_at = time.monotonic()
    try:
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, **detach,
        )
    except OSError as exc:
        raise LocalError("launch_failed", f"Could not launch {instance.name!r}: {exc}", stage="start") from exc

    deadline = started_at + timeout
    while True:
        returncode = process.poll()
        if returncode is not None:
            raise LocalError(
                "launch_exited", f"Launch process exited before {instance.name!r} was ready",
                stage="start", pid=process.pid, returncode=returncode,
            )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise LocalError(
                "launch_timeout", f"Timed out waiting for {instance.name!r}; launch process was not stopped",
                stage="start", pid=process.pid,
            )
        if _accepts_connections(instance, min(remaining, _PROBE_TIMEOUT), stage="start"):
            remaining = deadline - time.monotonic()
            if remaining > 0:
                try:
                    info = blender.info(instance, timeout=min(remaining, _INFO_TIMEOUT))
                except (ConnectError, ReplyTimeout, ReplyError):
                    pass  # Readiness is a read-only probe and can be retried.
                else:
                    state.record_started(
                        instance.name, info["pid"], argv, instance.host, instance.port, state.current_session(),
                    )
                    return {
                        "name": instance.name, "pid": info["pid"], "version": info["version"],
                        "background": info["background"], "elapsed": time.monotonic() - started_at,
                    }
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(remaining, _POLL_INTERVAL))


def stop(instance: Instance, *, force: bool = False) -> dict:
    record = state.get_started(instance.name)
    if record is None:
        raise ConfigError(
            "not_started_by_blc", f"Instance {instance.name!r} was not started by blc", stage="stop",
        )
    if (record.host, record.port) != (instance.host, instance.port):
        raise ConfigError(
            "endpoint_changed",
            f"Instance {instance.name!r} was started at {record.host}:{record.port}, "
            f"but is now configured as {instance.host}:{instance.port}",
            stage="stop",
        )
    try:
        blender.stop_process(instance, pid=record.pid, force=force, timeout=_INFO_TIMEOUT)
    except ConnectError as exc:
        if exc.code not in ("connect_refused", "connect_timeout"):
            raise
        state.clear_started(instance.name)
        return {"name": instance.name, "pid": record.pid, "stopped": True, "already_stopped": True}
    except BlenderError as exc:
        if exc.code != "pid_mismatch":
            raise
        state.clear_started(instance.name)
        raise ConfigError(exc.code, exc.message, stage="stop") from exc
    except ReplyTimeout as exc:
        raise ReplyTimeout(
            "instance_unresponsive",
            f"{instance.name!r} did not answer the exit request within {_INFO_TIMEOUT:g} s; it may only be busy "
            f"and still exit later. blc recorded process {record.pid} when it started this instance, but could "
            f"not confirm that it is still the process on {instance.host}:{instance.port}. If the instance stays "
            f"unresponsive, check that process on the machine running Blender and end it, then run "
            f"`blc stop {instance.name}` again to clear the record.",
            stage="stop", pid=record.pid,
        ) from exc
    except ReplyError:
        pass  # Exiting Blender closes or resets the connection; the port check confirms it.
    else:
        raise LocalError("exit_not_observed", "Blender replied normally to the exit request", stage="stop")

    deadline = time.monotonic() + _STOP_TIMEOUT
    while (remaining := deadline - time.monotonic()) > 0:
        if not _accepts_connections(instance, min(remaining, _PROBE_TIMEOUT), stage="stop"):
            state.clear_started(instance.name)
            return {"name": instance.name, "pid": record.pid, "stopped": True}
        time.sleep(min(max(0, deadline - time.monotonic()), _POLL_INTERVAL))
    raise LocalError(
        "still_listening", f"{instance.host}:{instance.port} still accepts connections after the exit request",
        stage="stop", pid=record.pid,
    )
