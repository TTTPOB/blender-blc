# blc

`blc` is a command-line client for the socket of Blender's official Blender Lab MCP add-on. It lets agents (and people) run Python in a running Blender, take window screenshots, render images, and start or stop Blender instances — without going through MCP and without tying itself to any agent host.

- Python 3.11+ standard library only; no runtime dependencies.
- Works on Linux, macOS, Windows, and WSL talking to Windows Blender. No platform special cases beyond where it keeps its files.
- Every call prints one JSON object; exit codes tell connection failures apart from "the code may have run but the reply was lost".

Design decisions are in [docs/adr/](docs/adr/README.md).

## Requirements

- Blender 5.1 or newer with the **Blender Lab MCP** add-on (`lab_blender_org/mcp`) installed and enabled.
- GUI Blender: the add-on starts its server automatically (preference *Auto Start*), on port 9876 by default. Online access must be allowed.
- Headless Blender: `blender -b --online-mode --command blender_mcp --host 127.0.0.1 --port 9877`.

## Install

```sh
uv tool install git+https://github.com/TTTPOB/blender-blc
blc --version
blc setup skill dsh               # also: codex, claude, opencode
```

`blc setup skill` copies the bundled agent skill into the host's user skill directory. It replaces an earlier copy installed by `blc`, and refuses (exit 7) if the directory was not installed by `blc` or was edited; `--force` overrides, `--dest` picks another directory.

## Configuration

Without a configuration file, `blc` uses one implicit instance, `local` = `127.0.0.1:9876`. Once the file exists, only what it lists is used — an empty or broken file is an error, not a fallback to `local`.

`blc config path` prints the location (Linux/macOS: `$XDG_CONFIG_HOME/blc/config.toml`; Windows: `%APPDATA%\blc\config.toml`). Write it by hand:

```toml
[instances.gui]
host = "127.0.0.1"
port = 9876
launch = ["/path/to/blender"]          # optional: lets `blc start gui` run it

[instances.bg]
host = "127.0.0.1"
port = 9877
launch = ["/path/to/blender", "-b", "--online-mode",
          "--command", "blender_mcp", "--host", "127.0.0.1", "--port", "9877"]
```

- `launch` is the full argv; whether Blender has a window is decided by that command alone.
- A headless instance listens on its `--port`; keep `port` equal to it.
- A GUI instance listens on the port in the add-on preferences (default 9876). To run a second GUI instance, set the port for that launch only:

  ```toml
  [instances.gui2]
  host = "127.0.0.1"
  port = 9879
  launch = ["/path/to/blender", "--python-expr",
            "import bpy; next(a.preferences for a in bpy.context.preferences.addons if a.module.endswith('.mcp')).port = 9879"]
  ```

  This does not write the saved preferences, unless you change other preferences in that Blender session and they are auto-saved on quit.
- Two Blenders on the same port do **not** fail on Windows (the add-on sets `SO_REUSEADDR`); keep ports distinct.

Other locations: cache (default output images) in `$XDG_CACHE_HOME/blc` / `%LOCALAPPDATA%\blc\cache`; session state `state.db` in `$XDG_STATE_HOME/blc` / `%LOCALAPPDATA%\blc`. Override with `BLC_CONFIG_DIR`, `BLC_CACHE_DIR`, `BLC_STATE_DIR`.

### Remote Blender

The add-on socket runs any code it receives, without authentication. Keep it on loopback and reach other machines through SSH port forwarding:

```sh
ssh -N -L 9876:127.0.0.1:9876 workstation
```

then point an instance at `127.0.0.1:9876`. `blc` never sends local paths to Blender; images come back over the socket.

## Choosing an instance

Order: `-i NAME` > `BLC_INSTANCE` > this session's `blc use NAME` > the only configured instance. Otherwise `blc` fails and lists the configured instances. `blc use` is per agent session (currently recognised via `DSH_SESSION_ID`); there is no global default.

When DSH sets `DSH_SQLITE_BROKER`, state writes for `use`, `start`, and `stop` go through that Unix socket. Broker errors are reported without writing directly. Without it, writes are local. Reads are always local and read-only.

## Commands

| Command | What it does |
|---|---|
| `blc doctor` | Step-by-step check: config, selection, connection, reply, Blender version, GUI/background, UI language, online access |
| `blc instances` | List configured instances and probe them in parallel (`ok` / `unreachable` / `no_reply`); `started` means blc has a local launch record, not that Blender is alive |
| `blc use NAME` | Select an instance for the current session |
| `blc config path` | Print the configuration file path |
| `blc exec -c CODE` (`--code`) / `--file PATH` / `--stdin` | Run Python in Blender; assign return data into `result` |
| `blc see [--max-size N] [-o PATH]` | Screenshot of the whole Blender window (GUI only) |
| `blc render [--camera] [--frame] [--resolution WxH] [--percentage] [--samples] [--engine] [-o PATH]` | Render a PNG without blocking the GUI; overrides are restored afterwards; `--engine` takes `eevee`, `cycles`, `workbench` or the id of any engine registered in that Blender |
| `blc fetch` / `blc fetch ID [-o PATH]` | List pending results in Blender's stash, or retrieve one |
| `blc start NAME` | Run the instance's `launch` command and wait until it answers |
| `blc stop NAME [--force]` | Stop an instance `blc` started; refuses on unsaved changes; if the exit request times out, reports the pid recorded at start |
| `blc setup skill TARGET` | Install the bundled agent skill |

```sh
blc exec -c 'import bpy; result["objects"] = [o.name for o in bpy.data.objects]'
# {"instance": "local", "instance_source": "implicit", "result": {"objects": ["Camera", "Cube", "Light"]}, "stdout": "", "stderr": ""}
```

### Recover a result

If an operation reports `fetch_failed`, use the returned `id` with `blc fetch ID` on the same instance rather than rerunning it. If a GUI render times out before returning an ID, wait for Blender to finish rendering, then run `blc fetch` to list pending results, newest first. Each entry includes `created_at` (Unix seconds) and its SHA-256.

Use `-o PATH` to choose where to save an image. A recovered exec result has the usual `result`, `stdout` and `stderr` fields, but the streams are empty: only `result` was stashed. Blender keeps at most three pending entries, and blc drops an entry after a successful fetch.

### Output and exit codes

Success: one JSON line on stdout, exit 0. Failure: stdout empty, one JSON line on stderr with `code`, `stage`, `message`, and Blender's `stdout`/`stderr` when present. A failed `exec` may also include `partial_result`: what the code had put into `result` before the error.

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | Blender reported an error, including refusals such as `render_busy` or `unsaved_changes` |
| 2 | usage error |
| 3 | could not connect before sending (nothing ran) |
| 4 | timed out after connecting — **outcome unknown** |
| 5 | configuration, session, or instance selection error |
| 6 | reply missing, truncated or malformed — **outcome unknown**; `fetch_failed` means Blender **produced the result**, so recover it with `blc fetch ID` |
| 7 | local input/output, disk, or install error |
| 130 | interrupted |

`blc` never retries on 4 or 6. Default read timeouts: `exec`/`see` 60 s, `render` 3600 s (`--timeout` overrides). A timeout means "no reply in time", not "offline" or "cancelled".

## Verified behaviour

Checked by hand on 2026-11-28 against Blender 5.2.1 LTS (Windows, add-on v1.0.0, Chinese UI), driven from WSL2 with mirrored networking. Not part of the test suite.

- **Image fetch.** Images go back in 40 KiB chunks over 4 parallel connections. 40 KiB of base64 stays under the GUI add-on's 64 KiB non-blocking send buffer, and 4 connections stay under the add-on's listen backlog of 5. A full-window screenshot (3840×2054, 2.65 MB, 65 chunks) took 17.4 s over 1 connection, 5.1 s over 4 and 9.8 s over 8; the sha256 matched every time. Through an SSH local forward to the same machine the times were 17.1 / 5.3 / 7.4 s. A slow remote SSH link was not tested.
- **Render.** A Cycles render at 921×518 took 8.5 s end to end in the GUI; a concurrent `exec` returned in 1.0 s. A second render returned `render_busy` without changing the active render's settings. The sha256 matched, and the overridden settings were restored after success, after a client timed out mid-render, and after Blender rejected `frame=10**20` part-way through applying the overrides. A synchronous background render at 576×324 took 2.0 s and also passed the checksum and settings checks. Interactive cancellation was not verified; do not use `bpy.ops.render.view_cancel()` to cancel an active render (it crashed Blender 5.2.1 in a probe).
- **`see` on a background instance** fails with `no_window` (exit 1).
- **`start`/`stop`.** A background instance was ready in 3.2 s and stopped in 0.5 s. A GUI instance on its own port (via `--python-expr`) was ready in 7.6 s. A second `start` on the same instance is refused with `port_in_use`. `stop` refused a dirty GUI instance with `unsaved_changes`, and `--force` stopped it in 1.0 s. `os._exit(0)` reaches the client as zero bytes followed by a connection reset.
- **`--python-expr` port override.** Worked in 3 out of 3 launches, and `userpref.blend` was byte-identical afterwards (after one normal quit and two `os._exit`).
- **Deferred results** (`check_is_finished`) work in the GUI. If the client disconnects mid-wait, the poller drops the request, but work Blender has already started keeps running. In the background, the add-on runs the code and then replies with an error.
- **Closed ports under WSL mirrored networking** time out instead of refusing the connection. `blc` reports such ports as unreachable (exit 3) only after the 3 s connect timeout.

## Known limitations

- Rendering blocks other requests on background instances. In the GUI, other requests can run while `blc render` waits, but scene edits may affect the image. Blender restores overridden settings even if the client disconnects, and rejects a second render with `render_busy` (exit 1).
- `stop` relies on `bpy.data.is_dirty`, which only reflects undo-tracked changes; script edits through `bpy.data` usually don't count.
- Large `exec` scripts may not get through to a GUI Blender (the add-on reads requests slowly and times them out). Large `exec` results are fetched in chunks, except deferred results from `check_is_finished`. Captured `stdout` and `stderr` still travel in a single reply, so large print output can truncate it.
- A script using `check_is_finished` on a background instance runs, then fails; the work it already did is not undone.
- The `eevee` engine mapping for Blender 4.2–4.x follows the documented identifier but has not been run on 4.x.

## Development

```sh
uv sync
uv run pytest
uv build
python scripts/wheel_smoke.py   # with only the wheel installed, outside the checkout
```
