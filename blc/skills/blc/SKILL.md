---
name: blc
description: Drive a running Blender through the official Blender Lab MCP add-on socket with the blc CLI — run Python in Blender, take window screenshots, render images, start and stop Blender instances. Use whenever a task needs to inspect or change a Blender scene.
---

# blc

`blc` sends Python code to a running Blender (the official Blender Lab MCP add-on must be enabled and its server running) and prints one JSON object per call.

## Pick the instance first

Run `blc instances` to see configured instances and whether they answer. Then, once per session:

```sh
blc use NAME          # remembers NAME for this agent session only
```

Or pass `-i NAME` before the subcommand (`blc -i bg exec -c ...`), or set `BLC_INSTANCE`. With exactly one configured instance, it is used automatically. Subagents do **not** inherit your `use` choice: when delegating, tell them the instance name.

Every JSON output has `instance` and `instance_source`; check them when it matters which Blender you touched.

## Output and exit codes

Success: one JSON line on stdout, exit 0. Failure: nothing on stdout, one JSON line on stderr with `code`, `stage`, `message` (plus Blender's `stdout`/`stderr` when it replied).

| Exit | Meaning | What to do |
|---|---|---|
| 1 | Blender replied with an error | read `message`/`stderr`, fix the code |
| 2 | bad command-line usage | fix the arguments |
| 3 | could not connect; nothing was sent | start Blender / check instance, retrying is safe |
| 4 | connected, then timed out: **outcome unknown** | do not blindly retry; inspect scene state first |
| 5 | config / session / instance selection problem | read `message`; `blc config path` shows the config file |
| 6 | reply missing or broken: **outcome unknown** | same as 4 |
| 7 | local file / disk / install problem | |

A timeout does not mean Blender is offline or that the work was cancelled — in a GUI Blender a long synchronous operation blocks every other request.

## Run Python: `blc exec`

```sh
blc exec -c 'import bpy; result["objects"] = [o.name for o in bpy.data.objects]'
blc exec --file script.py
cat script.py | blc exec --stdin
```

- Each call is a fresh namespace. `import bpy` yourself. Return data by assigning into the preset dict `result`; output is `{"result": ..., "stdout": ..., "stderr": ...}`.
- Keep `result` small (names, numbers, short lists). Use `see`/`render` for images, never base64 in `result`.
- Non-JSON values are converted with `repr` unless you pass `--strict-json`.
- Very large scripts may not get through to a GUI Blender; split them into several calls.
- `--timeout SECONDS` (default 60).
- Deferred results: if your code defines `check_is_finished()`, a GUI Blender polls it until it returns a JSON-serializable dict (that dict becomes `result`; `None` means keep waiting). A **background** Blender rejects this with an error **after already running your code**, so don't retry blindly there.

## Look at the window: `blc see`

```sh
blc see                    # full Blender window, original size
blc see --max-size 1600 -o shot.png
```

Prints the absolute path, width, height and bytes of the PNG. Read-only: does not change camera, frame or selection. Not available on a background (headless) instance — use `render` there.

## Render: `blc render`

```sh
blc render --engine eevee --resolution 1280x720 -o out.png
blc render --camera Camera.001 --frame 24 --samples 64
```

Overrides (`--camera --frame --resolution --percentage --samples --engine`) apply only to this render; scene settings are restored afterwards, also on failure. Rendering is synchronous: in a GUI Blender the interface and all other requests wait until it finishes. Default timeout 3600 s.

## Start and stop instances

```sh
blc start bg          # runs the instance's configured launch command, waits until it answers
blc stop bg           # only instances blc started; refuses with unsaved changes
blc stop bg --force
```

`stop` checks `bpy.data.is_dirty`, which only notices changes that went through the undo stack. Edits made by scripts through `bpy.data` usually do **not** mark the file dirty. Save anything you need (`bpy.ops.wm.save_as_mainfile(filepath=...)`) before `stop`.

## Diagnose

`blc doctor` checks config, instance selection, connection, reply, Blender version, GUI/background, UI language and online access, in order; steps after the first failure are `not_run`.

## Blender pitfalls

- **Localized UI**: node names follow the UI language. `nodes["Principled BSDF"]` raises KeyError in a non-English UI. Find nodes by type: `next(n for n in nodes if n.type == "BSDF_PRINCIPLED")`.
- **EEVEE engine id**: `BLENDER_EEVEE_NEXT` on 4.2–4.x, `BLENDER_EEVEE` on 5.x. (`blc render --engine eevee` maps it for you.)
- **Background mode**: the `gpu` module is not initialized before the first render; calling `gpu.platform.*` fails. Avoid `bpy.ops` that need a window/area context; prefer `bpy.data` APIs.
- **Animation curves on 5.x**: layered actions keep F-curves in channelbags. Use `bpy_extras.anim_utils.action_get_channelbag_for_slot(action, slot).fcurves`; `action.fcurves` comes back empty.
- **GUI blocking**: synchronous renders and long scripts freeze the GUI and queue every other request.
- The socket executes arbitrary code with no authentication. Never expose it beyond loopback; reach remote machines through `ssh -L`.
