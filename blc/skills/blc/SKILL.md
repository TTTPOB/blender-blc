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
| 4 | connected, then timed out: **outcome unknown** | for a GUI render, use `blc fetch` to look for the finished image; otherwise inspect scene state before retrying |
| 5 | config / session / instance selection problem | read `message`; `blc config path` shows the config file |
| 6 | reply missing or broken: **outcome unknown**; with `fetch_failed`, the operation produced a result | for `fetch_failed`, use `blc fetch ID` on the same instance, not the original command; otherwise treat like exit 4 |
| 7 | local file / disk / install problem | |

A timeout does not mean Blender is offline or that the work was cancelled — in a GUI Blender a long synchronous operation blocks every other request.

## Run Python: `blc exec`

```sh
blc exec -c 'import bpy; result["objects"] = [o.name for o in bpy.data.objects]'
blc exec --file script.py
cat script.py | blc exec --stdin
```

- Each call is a fresh namespace. `import bpy` yourself. Return data by assigning into the preset dict `result`; output is `{"result": ..., "stdout": ..., "stderr": ...}`.
- Large `result` values are fetched in chunks. Keep them reasonably sized, use `see`/`render` for images, and avoid large prints: `stdout` and `stderr` still travel in a single reply.
- Non-JSON values are converted with `repr` unless you pass `--strict-json`.
- Very large scripts may not get through to a GUI Blender; split them into several calls.
- `--timeout SECONDS` (default 60).
- Deferred results: if your code defines `check_is_finished()`, a GUI Blender polls it until it returns a JSON-serializable dict (that dict becomes `result`; `None` means keep waiting). Deferred results are not chunked. A **background** Blender rejects this with an error **after already running your code**, so don't retry blindly there.

### File paths in Python code

Blender reads and writes files on its own machine, using its own path syntax. For example, Windows Blender needs `C:\...`, not a WSL `/mnt/c/...` path or a path on the agent's machine.

If a file is only on the agent's machine, transfer it first with `scp`, a shared folder, or, for small files, send the bytes through `blc exec` and write them in Blender. If you can't transfer it, ask the user. Return data via `result`, `see`/`render`, or `blc fetch`, not as Blender-side paths.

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

- Overrides (`--camera --frame --resolution --percentage --samples --engine`) apply only to this render; Blender restores the overridden settings on completion or failure.
- In a GUI Blender, `blc render` waits for the PNG while the interface and other requests remain responsive. Avoid changing the scene during the render: edits may affect the image, and overridden settings are reset to their pre-render values.
- An already-running render returns `render_busy`; Blender does not queue a second one. `blc` does not provide a cancel command. If Blender finishes without writing a PNG, `blc` returns `render_cancelled`. Both errors exit 1.
- Default timeout 3600 s. A timeout or disconnect does not cancel a GUI render; Blender still restores the settings and keeps the completed image in its stash. After exit 4, wait for the render to finish and run `blc fetch` on the same instance to find the image. Background Blender renders synchronously and blocks other requests.

## Recover results: `blc fetch`

```sh
blc fetch                   # list pending entries, newest first
blc fetch ID                # use the ID from the list or a fetch_failed error
blc fetch ID -o out.png     # choose the local path for an image
```

Blender keeps the three most recent pending entries and blc drops each after successful retrieval. A recovered exec result uses the usual output shape with empty `stdout` and `stderr`.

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
- **GUI blocking**: long `exec` scripts can freeze the GUI and delay other requests.
- The socket executes arbitrary code with no authentication. Never expose it beyond loopback; reach remote machines through `ssh -L`.
