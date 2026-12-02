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

If DSH sets `DSH_SQLITE_BROKER`, session and start/stop records are written through that socket. Broker errors report the socket path; `blc` does not write directly on failure.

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
blc exec --stdin <<'EOF'
import bpy
result["count"] = len(bpy.data.objects)
EOF
```

`-c` is also spelled `--code`. For multi-line code, `--stdin` with a quoted heredoc (`<<'EOF'`) or `--file` avoids shell quoting.

- Each call is a fresh namespace. `import bpy` yourself. Return data by assigning into the preset dict `result`; output is `{"result": ..., "stdout": ..., "stderr": ...}`.
- Large `result` values are fetched in chunks. Keep them reasonably sized, use `see`/`render` for images, and avoid large prints: `stdout` and `stderr` still travel in a single reply.
- Non-JSON values are converted with `repr` unless you pass `--strict-json`.
- Very large scripts may not get through to a GUI Blender; split them into several calls.
- An error does not undo anything: changes the code made before it raised stay in Blender. If `result` already held data, the error output usually includes it as `partial_result` (omitted when it is not plain JSON, or too large to fit in the error reply). Tracebacks name your code `<code>` with its own line numbers. Check the scene before running the code again, and prefer scripts that can safely run twice.
- `--timeout SECONDS` (default 60). For work that takes longer, see [Long-running work](#long-running-work).
- Deferred results: if your code defines `check_is_finished()`, a GUI Blender polls it until it returns a JSON-serializable dict (that dict becomes `result`; `None` means keep waiting). Deferred results are not chunked. A **background** Blender rejects this with an error **after already running your code**, so don't retry blindly there.

### File paths in Python code

Blender reads and writes files on its own machine, using its own path syntax. For example, Windows Blender needs `C:\...`, not a WSL `/mnt/c/...` path or a path on the agent's machine.

If a file is only on the agent's machine, transfer it first with `scp`, a shared folder, or, for small files, send the bytes through `blc exec` and write them in Blender. If you can't transfer it, ask the user. Return data via `result`, `see`/`render`, or `blc fetch`, not as Blender-side paths.

## Long-running work

Python sent with `exec` runs on Blender's main thread. While it runs, a GUI Blender's interface and all other requests wait. Operations that also freeze the interface when a person runs them from the menus (applying heavy modifiers, large imports, saving big files, initializing a rigid body world) freeze it the same way through `blc`. What you must avoid is doing worse than the UI:

1. **Measure first.** Try the work at a small scale (a few frames, a low-poly proxy, one object) and time it before running it in full.
2. **Keep per-vertex work out of Python loops.** Reading or transforming mesh data element by element in Python takes tenths of a second per 100,000 vertices; repeated for every object and every step, it blocks a GUI Blender for minutes. Read whole arrays with `foreach_get` into NumPy, or use functions implemented in C, such as `bmesh` operators, `bm.transform(matrix)` and `mathutils.bvhtree.BVHTree.FromBMesh`. Narrow the work first with a cheap test, such as bounding boxes or a low-poly proxy, and run the expensive step only where it is needed. Work that stays heavy goes to a background instance (step 6).
3. **Use Blender's background jobs where the UI has one**, instead of a Python loop such as stepping `scene.frame_set` through a simulation. A job runs off the main thread; it may lock the interface, but `blc` still answers short calls. The table, checked against Blender 5.2.1, shows only how to start each job in a GUI instance: set up the scene, the active or selected objects and the operator's settings first, and check the operator's `.poll()`.

   | Work | Start it with | Finished when |
   |---|---|---|
   | Render | `blc render` | the command returns the image (on a timeout, see [Render](#render-blc-render)) |
   | Cycles texture bake | `bpy.ops.object.bake('INVOKE_DEFAULT', type=...)` | `bpy.app.is_job_running('OBJECT_BAKE')` is false and the target image changed |
   | Rigid body / cloth cache | `bpy.ops.ptcache.bake_all('INVOKE_DEFAULT', bake=True)` | `bpy.context.window_manager.is_interface_locked` is false, the cache's `point_cache.is_baked` is true and `point_cache.info` lists the frames you need (a cancelled bake can also count as baked) |
   | Fluid | `bpy.ops.fluid.bake_all('INVOKE_DEFAULT')` with the domain active | `domain_settings.is_cache_baking_any` is false, the matching `has_cache_baked_*` is true and the expected frames exist |
   | Geometry Nodes simulation | `bpy.ops.object.simulation_nodes_cache_bake('INVOKE_DEFAULT')`; an existing disk bake may first ask to be overwritten | the interface unlocks and the baked frames exist |
   | Alembic export | `bpy.ops.wm.alembic_export('EXEC_DEFAULT', filepath=..., as_background_job=True)` to a new path | the interface has locked and unlocked again, and the file opens with the last frame present |

   Starting a job returns soon (`RUNNING_MODAL` or `FINISHED`) after some preparation on the main thread, which means it was submitted, not that it finished. Check with separate short `blc exec` calls a few seconds apart, and verify the output. A first "not running" or "unlocked" reading can mean the job has not started yet. The interface lock is global: it says some job holds it, not which one. EEVEE cannot bake textures. Through `blc`, OBJ export, USD export and saving a `.blend` run synchronously.
4. **While a job runs, send only short read-only calls.** Do not change the scene. The job reads and writes the same scene data on another thread, and `blc` code runs from a timer that the interface lock does not stop. Blender documents that data must not be modified from timers while the interface is locked, because the job may conflict with it or crash. One scene edit sent during a rigid body bake left Blender unresponsive.
5. **Split work that has no job but can be divided** (per frame, per object) into several short `exec` calls that each return progress.
6. **Use a separate background instance** for heavy work that can't be split, or that would block a GUI the user is working in: save the file, open it in the background instance, run the work there, then bring the result back. A background instance has no jobs: call the synchronous form (`EXEC_DEFAULT`; for Alembic leave out `as_background_job`) and give the call a long enough `--timeout`.

`blc` cannot cancel a job. Some jobs, such as renders and texture bakes, can be cancelled by the user in Blender (Esc or the cancel button in the status bar); for others, wait for them to finish.

If heavy synchronous work times out (exit 4), Blender is probably still busy. Do not resend it. Every so often run `blc exec -c 'pass' --timeout 10` until it answers, then inspect the scene.

## Look at the window: `blc see`

```sh
blc see                    # full Blender window, original size
blc see --max-size 1600 -o shot.png
```

Prints the absolute path, width, height and bytes of the PNG. Read-only: does not change camera, frame or selection. Not available on a background (headless) instance — use `render` there.

The screenshot shows whatever covers the window. Blender started without a file shows its splash screen over the middle of the viewport, so objects near the origin look missing. When you start a GUI Blender yourself, put the `.blend` path at the end of the command line (or of the instance's `launch` command); Blender then opens it without the splash screen. Turning off the splash screen permanently (`preferences.view.show_splash = False`, then `bpy.ops.wm.save_userpref()` unless preferences auto-save) changes the user's preferences, so ask first. Before concluding from a screenshot that something is missing, check that no dialog or popup covers it.

## Render: `blc render`

```sh
blc render --engine eevee --resolution 1280x720 -o out.png
blc render --camera Camera.001 --frame 24 --samples 64
```

- Overrides (`--camera --frame --resolution --percentage --samples --engine`) apply only to this render; Blender restores the overridden settings on completion or failure.
- In a GUI Blender, `blc render` waits for the PNG while the interface and other requests remain responsive. Avoid changing the scene during the render: edits may affect the image, and overridden settings are reset to their pre-render values.
- An already-running render returns `render_busy`; Blender does not queue a second one. `blc` does not provide a cancel command. If Blender finishes without writing a PNG, `blc` returns `render_cancelled`. Both errors exit 1.
- `--engine` accepts `eevee`, `cycles`, `workbench`, or the exact id of any engine registered in that Blender, including engines of enabled add-ons; see [Render engines](#render-engines). An unknown id fails with `invalid_engine`. `--samples` works only for EEVEE, Cycles and Workbench (Workbench takes 1, 5, 8, 11, 16 or 32 anti-aliasing samples); otherwise it fails with `invalid_samples`. Both errors exit 1 without rendering.
- Default timeout 3600 s. A timeout or disconnect does not cancel a GUI render; Blender still restores the settings and keeps the completed image in its stash. After exit 4, wait for the render to finish and run `blc fetch` on the same instance to find the image. Background Blender renders synchronously and blocks other requests.
- Your agent host may stop a tool call sooner than `--timeout`. Run each long render as its own command, as a background job of your shell tool if the host has one. If the host stops `blc` mid-render, the GUI render still finishes: recover it with `blc fetch` instead of rendering again.
- If a render ends with exit 6 and the next calls fail with exit 3, Blender has probably crashed, for example from a GPU driver timeout. Don't rerun the same render in that GUI Blender: render on the CPU or in a background instance, and ask the user before restarting a GUI Blender they use.

## Render engines

List the engine ids this Blender accepts. Assigning an unknown id fails and the error lists every valid one; nothing changes. The RNA enum of `scene.render.engine` and `RenderEngine.__subclasses__()` both miss engines, so don't use them.

```sh
blc exec --stdin <<'EOF'
import bpy
try:
    bpy.context.scene.render.engine = "?"
except TypeError as exc:
    result["engines"] = str(exc)
EOF
```

Ids are case-sensitive. Each engine keeps its settings in its own group: Cycles in `scene.cycles`, EEVEE in `scene.eevee`, Workbench in `scene.display` (`render_aa`, and `shading.light`, `shading.color_type`), and add-on engines in a group they register on the scene. Settings changed with `exec` stay in the scene; only `blc render` overrides are restored afterwards.

Reference for settings checked on a real Blender: [Cycles](engines/cycles.md), [EEVEE](engines/eevee.md), [LuxCore](engines/luxcore.md) (add-on; set a halt condition before rendering or it never stops, and route its `DENOISED` pass to the compositor output or `blc render` returns the noisy image). For any other engine or version, read the group's settings from Blender instead of guessing names:

```sh
blc exec --stdin <<'EOF'
import bpy
scene = bpy.context.scene
# Groups registered on the scene; engine settings are among them.
result["groups"] = [p.identifier for p in scene.bl_rna.properties if p.type == "POINTER"]
group = scene.cycles  # the group to inspect
result["settings"] = {
    p.identifier: {
        "type": p.type,
        "default": getattr(p, "default", None),
        "values": [item.identifier for item in getattr(p, "enum_items", [])],
        "description": p.description,
    }
    for p in group.bl_rna.properties if p.identifier != "rna_type"
}
EOF
```

This lists names, types and defaults; read current values with `getattr(group, name)`. Some enums are filled at run time and list no values here; assigning an invalid value to them also lists the valid ones. Settings of type `POINTER` are nested settings groups or links to data such as a camera or world; inspect groups the same way. Before a long render, try the settings on a small one (`--resolution 320x180`, few samples) and time it.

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

Don't put `--factory-startup` in a `launch` command: Blender then ignores the user's preferences, including the enabled MCP add-on, so `blc` cannot connect.

To experiment without touching the user's instances, give `blc` its own configuration: point `BLC_CONFIG_DIR`, `BLC_STATE_DIR` and `BLC_CACHE_DIR` at a scratch directory whose `config.toml` defines an instance on a free port with a `launch` command (the blc README shows how to put a GUI instance on another port), then `blc start` it and `blc stop` it when done.

If Blender does not answer the exit request, `stop` returns `instance_unresponsive` (exit 4) with the `pid` blc recorded when it started the instance. Blender may only be busy and exit once it gets to the request. The pid is not verified: before ending it, check on the machine running Blender that it is still the Blender process for that instance, and ask the user first if they use that instance, since unsaved work is lost. Then end it (for example `taskkill /PID <pid> /F` on Windows or `kill <pid>` elsewhere) and run `blc stop NAME` again to clear the record. `--force` does not kill a hung process.

`stop` checks `bpy.data.is_dirty`, which only notices changes that went through the undo stack. Edits made by scripts through `bpy.data` usually do **not** mark the file dirty. Save anything you need (`bpy.ops.wm.save_as_mainfile(filepath=...)`) before `stop`.

`stop` refuses instances blc did not start (`not_started_by_blc`). To close one of those, for example a Blender you launched with your own command, ask Blender to quit from a timer, so that the reply reaches you before Blender exits:

```sh
blc exec -c 'import bpy; result["dirty"] = bpy.data.is_dirty; bpy.app.timers.register(lambda: bpy.ops.wm.quit_blender() and None, first_interval=0.5)'
blc exec -c pass --timeout 5   # exit 3 once Blender has closed
```

Calling `quit_blender` directly in the code ends Blender before it replies, so blc reports the outcome as unknown. With unsaved changes, a GUI Blender asks whether to save instead of quitting; script edits that left `dirty` false are lost without a prompt, so save what you need first. Close only Blenders you started, or ask the user first.

## Diagnose

`blc doctor` checks config, instance selection, connection, reply, Blender version, GUI/background, UI language and online access, in order; steps after the first failure are `not_run`.

## Blender pitfalls

- **Localized UI**: node names follow the UI language. `nodes["Principled BSDF"]` raises KeyError in a non-English UI. Find nodes by type: `next(n for n in nodes if n.type == "BSDF_PRINCIPLED")`.
- **EEVEE engine id**: `BLENDER_EEVEE_NEXT` on 4.2–4.x, `BLENDER_EEVEE` on 5.x. (`blc render --engine eevee` maps it for you.)
- **Background mode**: the `gpu` module is not initialized before the first render; calling `gpu.platform.*` fails. Avoid `bpy.ops` that need a window/area context; prefer `bpy.data` APIs.
- **Animation curves on 5.x**: layered actions keep F-curves in channelbags. Use `bpy_extras.anim_utils.action_get_channelbag_for_slot(action, slot).fcurves`; `action.fcurves` comes back empty.
- The socket executes arbitrary code with no authentication. Never expose it beyond loopback; reach remote machines through `ssh -L`.
