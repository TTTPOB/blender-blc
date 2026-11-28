"""Command-line entry point for the Blender socket client."""

import argparse
import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from blc import __version__, blender, launch, output, paths, selection, skill, state
from blc.config import Config, Instance, load_config
from blc.errors import BlcError, ConfigError, ConnectError, LocalError, ReplyTimeout

_PROBE_TIMEOUT = 3.0
_DOCTOR_STEPS = (
    "config", "selection", "connect", "reply", "blender_version", "mode",
    "ui_language", "online_access",
)


def _resolution(text: str) -> tuple[int, int]:
    if re.fullmatch(r"[0-9]+x[0-9]+", text):
        width, height = map(int, text.split("x"))
        if width > 0 and height > 0:
            return width, height
    raise argparse.ArgumentTypeError("expected WIDTHxHEIGHT with positive integers")


def _timeout(text: str) -> float:
    seconds = float(text)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("expected a finite positive number of seconds")
    return seconds


def _parser() -> output.JsonArgumentParser:
    parser = output.JsonArgumentParser(prog="blc")
    parser.add_argument("-i", "--instance", metavar="NAME", help="select an instance for this command")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=output.JsonArgumentParser)
    commands.add_parser("doctor", help="diagnose configuration and the Blender connection")
    commands.add_parser("instances", help="list and probe configured instances")
    use = commands.add_parser("use", help="select an instance for this session")
    use.add_argument("name", metavar="NAME")
    config = commands.add_parser("config", help="show configuration information")
    config.add_subparsers(required=True, parser_class=output.JsonArgumentParser).add_parser("path")

    execute = commands.add_parser("exec", help="execute Python in Blender")
    source = execute.add_mutually_exclusive_group(required=True)
    source.add_argument("-c", "--code", dest="code", metavar="CODE")
    source.add_argument("--file", type=Path, metavar="PATH")
    source.add_argument("--stdin", action="store_true")
    execute.add_argument("--strict-json", action="store_true")
    execute.add_argument("--timeout", type=_timeout, default=60.0, metavar="SECONDS")

    see = commands.add_parser("see", help="take a Blender window screenshot")
    see.add_argument("--max-size", type=int, metavar="N")
    see.add_argument("-o", dest="out", type=Path, metavar="PATH")
    see.add_argument("--timeout", type=_timeout, default=60.0, metavar="SECONDS")
    render = commands.add_parser("render", help="render a PNG from Blender")
    render.add_argument("--camera", metavar="NAME")
    render.add_argument("--frame", type=int, metavar="N")
    render.add_argument("--resolution", type=_resolution, metavar="WxH")
    render.add_argument("--percentage", type=int, metavar="N")
    render.add_argument("--samples", type=int, metavar="N")
    render.add_argument("--engine", choices=("eevee", "cycles", "workbench"))
    render.add_argument("-o", dest="out", type=Path, metavar="PATH")
    render.add_argument("--timeout", type=_timeout, default=3600.0, metavar="SECONDS")

    fetch = commands.add_parser("fetch", help="list or recover pending Blender results")
    fetch.add_argument("id", nargs="?", metavar="ID")
    fetch.add_argument("-o", dest="out", type=Path, metavar="PATH")

    start = commands.add_parser("start", help="start a configured Blender instance")
    start.add_argument("name", metavar="NAME")
    stop = commands.add_parser("stop", help="stop a Blender instance started by blc")
    stop.add_argument("name", metavar="NAME")
    stop.add_argument("--force", action="store_true")
    setup = commands.add_parser("setup", help="install client resources")
    install = setup.add_subparsers(required=True, parser_class=output.JsonArgumentParser).add_parser("skill")
    install.add_argument("target", choices=(*skill.TARGETS, "claude-code"))
    install.add_argument("--dest", type=Path, metavar="PATH")
    install.add_argument("--force", action="store_true")
    return parser


def _config_path() -> dict:
    path = paths.config_path()
    return {"path": str(path), "exists": path.exists()}


def _read_code(args: argparse.Namespace) -> str:
    try:
        if args.code is not None:
            code = args.code
            code.encode("utf-8")  # POSIX argv can contain surrogate-escaped bytes.
        elif args.file is not None:
            code = args.file.read_bytes().decode("utf-8")
        else:
            stream = getattr(sys.stdin, "buffer", None)
            code = stream.read().decode("utf-8") if stream is not None else sys.stdin.read()
    except (OSError, UnicodeError) as exc:
        raise LocalError(
            "source_read_failed", f"Cannot read Python source as UTF-8: {exc}", stage="input",
        ) from exc
    return code.replace("\r\n", "\n")


def _error_fields(err: BlcError) -> dict:
    return {"code": err.code, "stage": err.stage, "message": err.message}


def _doctor_steps(values: dict, err: BlcError | None = None) -> list[dict]:
    steps = []
    for name in _DOCTOR_STEPS:
        if name in values:
            steps.append({"name": name, "status": "ok", "value": values[name]})
        elif err is not None:
            steps.append({"name": name, "status": "failed", "error": _error_fields(err)})
            err = None
        else:
            steps.append({"name": name, "status": "not_run"})
    return steps


def _doctor_info(instance: Instance, values: dict) -> None:
    endpoint = {"host": instance.host, "port": instance.port}
    try:
        info = blender.info(instance, timeout=_PROBE_TIMEOUT)
    except BlcError as err:
        if not isinstance(err, ConnectError):
            values["connect"] = endpoint
        raise
    values.update(
        connect=endpoint,
        reply=True,
        blender_version=info["version"],
        mode="background" if info["background"] else "gui",
        ui_language=info["language"],
        online_access=info["online_access"],
    )


def _probe(instance: Instance) -> dict:
    try:
        info = blender.info(instance, timeout=_PROBE_TIMEOUT)
    except ConnectError:
        return {"status": "unreachable"}
    except ReplyTimeout:
        return {"status": "no_reply"}
    except BlcError as err:
        return {"status": "error", "code": err.code}
    return {"status": "ok", **{key: info[key] for key in ("version", "background", "pid")}}


def _instances(config: Config, flag: str | None) -> dict:
    try:
        selected, source = selection.resolve_instance(config, flag)
        payload = {"selected": selected.name, "selected_source": source}
    except ConfigError as err:
        payload = {
            "selected": None,
            "selected_source": None,
            "selection_error": {**_error_fields(err), **err.details},
        }

    instances = list(config.instances.values())
    rows = [
        {
            "name": instance.name,
            "host": instance.host,
            "port": instance.port,
            "has_launch": instance.launch is not None,
            "started": state.get_started(instance.name) is not None,
        }
        for instance in instances
    ]
    pool = ThreadPoolExecutor(max_workers=len(instances))
    try:
        for row, probe in zip(rows, pool.map(_probe, instances)):
            row.update(probe)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return {**payload, "instances": rows}


def _launch(args: argparse.Namespace, config: Config) -> dict:
    try:
        instance, _ = selection.resolve_instance(config, args.name)
    except ConfigError as err:
        err.details["instance_source"] = "argument"
        raise
    if args.command == "start":
        return launch.start(instance)
    return launch.stop(instance, force=args.force)


def _act(args: argparse.Namespace, instance: Instance) -> dict:
    if args.command == "exec":
        return blender.execute_code(instance, _read_code(args), strict_json=args.strict_json, timeout=args.timeout)
    if args.command == "fetch":
        return blender.fetch(instance, args.id, out=args.out)
    if args.command == "see":
        return blender.screenshot(instance, max_size=args.max_size, out=args.out, timeout=args.timeout)
    return blender.render(
        instance, camera=args.camera, frame=args.frame, resolution=args.resolution,
        percentage=args.percentage, samples=args.samples, engine=args.engine,
        out=args.out, timeout=args.timeout,
    )


def main(argv: list[str] | None = None) -> int:
    name = source = None
    doctor = None
    try:
        try:
            args = _parser().parse_args(argv)
            command = args.command
            if command == "config":
                payload = _config_path()
            elif command == "setup":
                payload = skill.install_skill(args.target, dest=args.dest, force=args.force)
            else:
                if command in ("start", "stop", "use"):
                    name = args.name
                    source = "session" if command == "use" else "argument"
                elif command != "instances" and args.instance is not None:
                    name, source = args.instance, "flag"
                if command == "doctor":
                    doctor = {}

                config = load_config()
                if command == "instances":
                    payload = _instances(config, args.instance)
                elif command == "use":
                    selection.use_instance(config, args.name)
                    payload = {}
                elif command in ("start", "stop"):
                    payload = _launch(args, config)
                else:
                    if doctor is not None:
                        doctor["config"] = {"path": str(config.path), "implicit": config.implicit}
                    instance, source = selection.resolve_instance(config, args.instance)
                    name = instance.name
                    if doctor is not None:
                        doctor["selection"] = {"instance": name, "instance_source": source}
                        _doctor_info(instance, doctor)
                        payload = {"steps": _doctor_steps(doctor)}
                    else:
                        payload = _act(args, instance)
            return output.emit_ok(payload, instance=name, source=source)
        except BlcError as err:
            if doctor is not None:
                err.details["steps"] = _doctor_steps(doctor, err)
            return output.emit_error(err, instance=name, source=source)
    except KeyboardInterrupt:
        return output.emit_interrupted(instance=name, source=source)
