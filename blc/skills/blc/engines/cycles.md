# Cycles settings

Engine id `CYCLES`. Settings live in `bpy.context.scene.cycles` unless noted. Checked on Blender 5.2.1; on other versions, list the group first (see "Render engines" in SKILL.md).

## Device

- `scene.cycles.device`: `CPU` or `GPU`. `GPU` renders on a GPU only if the Cycles preferences have a compute backend with a usable device; otherwise use `CPU`.
- Check what the machine offers without changing anything:

  ```python
  prefs = bpy.context.preferences.addons["cycles"].preferences
  prefs.refresh_devices()
  result["backend"] = prefs.compute_device_type          # NONE, CUDA, OPTIX, HIP, ONEAPI (METAL on macOS)
  result["devices"] = [(d.name, d.type, d.use) for d in prefs.devices]
  ```

  A backend can be set even when no matching GPU exists. Only non-CPU entries in `prefs.devices` show real GPUs. Changing `compute_device_type` or `d.use` changes the user's preferences; ask first.

## Sampling and time

| Setting | Default | Notes |
|---|---|---|
| `samples` | 4096 | What `blc render --samples` sets |
| `use_adaptive_sampling`, `adaptive_threshold` | True, 0.01 | A higher threshold stops earlier: faster, noisier |
| `adaptive_min_samples` | 0 | 0 picks automatically |
| `time_limit` | 0 | Seconds per frame, 0 = no limit |
| `preview_samples` and other `preview_*` | | Viewport counterparts |

## Denoising

| Setting | Default | Values |
|---|---|---|
| `use_denoising` | True | |
| `denoiser` | `OPENIMAGEDENOISE` | Depends on the machine; `OPTIX` needs an NVIDIA GPU |
| `denoising_input_passes` | `RGB_ALBEDO_NORMAL` | `RGB`, `RGB_ALBEDO`, `RGB_ALBEDO_NORMAL` |
| `denoising_prefilter` | `ACCURATE` | `NONE`, `FAST`, `ACCURATE` |
| `denoising_quality` | `HIGH` | `HIGH`, `BALANCED`, `FAST` |
| `denoising_use_gpu` | False | |

## Light paths

| Setting | Default | Notes |
|---|---|---|
| `max_bounces` | 12 | Caps all of the below |
| `diffuse_bounces`, `glossy_bounces` | 4, 4 | |
| `transmission_bounces` | 12 | Glass and refraction |
| `volume_bounces` | 0 | Raise to 1–2 for scattering inside volumes (smoke, milky or jade-like materials) |
| `transparent_max_bounces` | 8 | Many stacked transparent surfaces turn black once exceeded |
| `caustics_reflective`, `caustics_refractive` | True, True | |
| `blur_glossy` | 1.0 | "Filter Glossy", 0–10; there is no `filter_glossy` |
| `sample_clamp_direct`, `sample_clamp_indirect` | 0, 10 | Lower values remove fireflies, 0 = off |
| `light_sampling_threshold` | 0.01 | |

## Shadow caustics (MNEE)

Sharp caustics from refractive objects onto diffuse surfaces need three flags:

- `light.cycles.is_caustics_light` on the light data (`obj.data`)
- `obj.cycles.is_caustics_caster` on the refractive objects
- `obj.cycles.is_caustics_receiver` on the surfaces that receive them

Receivers must be diffuse surfaces; glass objects and volumes don't receive them. On complex refractive meshes, especially with a volume inside, the solver can fail and make the scene darker than without it. Compare against a render with the flags off.

## Other

- `seed`, `use_animated_seed`: noise pattern, and whether it changes per frame.
- `scene.render.film_transparent`: transparent background; `film_transparent_glass` also makes glass see-through to it.
- `scene.render.use_persistent_data`: keeps scene data between renders, faster for repeated renders.
- Motion blur: `scene.render.use_motion_blur`, `scene.render.motion_blur_shutter`.
