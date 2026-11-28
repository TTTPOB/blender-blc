# LuxCore settings

Engine id `LUXCORE`, from the BlendLuxCore add-on (not bundled with Blender). Settings live in `bpy.context.scene.luxcore` unless noted. Checked with BlendLuxCore 2.11.1 (pyluxcore 2.11.2) on Blender 5.2.1, rendering on the CPU; GPU rendering was not tried. On other versions, list the groups first (see "Render engines" in SKILL.md).

## Two things to set before every render

1. **A halt condition.** `halt.enable` is False by default, and LuxCore then renders until stopped: `blc render` waits until it times out. `blc render --samples` does not work for LuxCore; set the condition with `exec`:

   ```python
   halt = bpy.context.scene.luxcore.halt
   halt.enable = True
   halt.use_samples, halt.samples = True, 64      # samples per pixel, at least 2
   # or: halt.use_time, halt.time = True, 120     # seconds
   # or: halt.use_noise_thresh = True             # see below
   ```

   With several conditions on, the first one reached stops the render.

2. **Materials.** LuxCore uses its own material node trees. A material built with Blender's nodes (Principled BSDF and so on) renders as a grey fallback, with only a `Missing node tree` warning in the log, unless `material.luxcore.use_cycles_nodes = True`. `bpy.ops.luxcore.use_cycles_nodes_everywhere()` sets it on every material. This translates only a limited set of nodes when rendering; it does not create LuxCore node trees. Check the render against what you expect.

## Engine and device: `scene.luxcore.config`

| Setting | Default | Values / notes |
|---|---|---|
| `engine` | `PATH` | `PATH`, `BIDIR`. Bidirectional handles caustics better but always renders on the CPU |
| `device` | `CPU` | `CPU`, `OCL`. `OCL` means GPU, also when the add-on uses its CUDA backend |
| `sampler` | `SOBOL` | `SOBOL`, `METROPOLIS`, `RANDOM` |
| `light_strategy` | `LOG_POWER` | `LOG_POWER`, `POWER`, `UNIFORM` |
| `use_tiles` | False | Tiled path tracing (PATH only) |
| `seed`, `use_animated_seed` | 1, False | |
| `bidir_path_maxdepth`, `bidir_light_maxdepth` | 10, 10 | BIDIR path lengths |

GPU devices: the add-on preference `gpu_backend` (`OPENCL` or `CUDA`) picks the API. Find the add-on's preferences with `next(a.preferences for a in bpy.context.preferences.addons if a.module.endswith("blendluxcore"))`; changing them changes the user's preferences, so ask first. `bpy.ops.luxcore.update_opencl_devices()` refreshes `scene.luxcore.devices.devices`, whose entries have `name`, `type` and `enabled`. `scene.luxcore.devices.use_native_cpu` (True) adds CPU threads to a GPU render.

## Path depth and clamping: `scene.luxcore.config.path`

| Setting | Default |
|---|---|
| `depth_total` | 12 |
| `depth_diffuse`, `depth_glossy` | 4, 4 |
| `depth_specular` | 12 |
| `use_clamping`, `clamping` | False, 10 |
| `hybridbackforward_enable` | False; also traces from the lights, which helps caustics with PATH |

## Halt by noise

`halt.noise_thresh` (default 5, range 0–255) is the target noise level in 1/256 steps, so lower is cleaner. The first check happens after `halt.noise_thresh_warmup + halt.noise_thresh_step` samples (64 + 64 by default).

## Caches

- `config.photongi`: photon cache for indirect light and caustics. `enabled` (False), `indirect_enabled` (True), `caustic_enabled` (False), `photon_maxcount` (20, in millions), `photon_maxdepth` (8).
- `config.envlight_cache`: `enabled` (False), `quality` (0.5). Also needs `scene.world.luxcore.use_envlight_cache` and, for lights, `light.luxcore.use_envlight_cache` on the light data; both are True by default.
- `config.dls_cache`: direct light sampling cache; when `enabled`, it replaces `config.light_strategy` in final renders.
- Each cache has `save_or_overwrite` and `file_path`. Use an absolute path in Blender's own path syntax; `//` relative paths are not accepted.

The settings were checked; how much the caches help was not measured.

## Denoiser: `scene.luxcore.denoiser`

| Setting | Default | Values |
|---|---|---|
| `enabled` | False | |
| `type` | `OIDN` | `OIDN`, `BCD` |
| `filter_spikes` | False | Removes fireflies before denoising |
| `max_memory_MB` | 6000 | OIDN memory limit |

## Other operators

- `bpy.ops.luxcore.use_cycles_settings()`: turns on material compatibility and applies Cycles-style light and world settings.
- `bpy.ops.luxcore.convert_to_v23()` only upgrades scenes made with LuxCore 2.2 or earlier; it is not a Cycles converter.
