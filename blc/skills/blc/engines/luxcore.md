# LuxCore settings

Engine id `LUXCORE`, from the BlendLuxCore add-on (not bundled with Blender). Settings live in `bpy.context.scene.luxcore` unless noted. Checked with BlendLuxCore 2.11.1 (pyluxcore 2.11.2) on Blender 5.2.1, rendering on the CPU; GPU rendering was not tried. On other versions, list the groups first (see "Render engines" in SKILL.md).

## Check before every render

1. **A halt condition.** LuxCore uses `scene.luxcore.halt`, unless the view layer being rendered has its own `view_layer.luxcore.halt.enable` set; then that view layer's conditions apply. Both have `enable` False by default. Without an enabled condition, a still image with one view layer renders until stopped, so `blc render` waits until it times out; with several enabled view layers or an animation, the render fails with "Missing halt condition". `blc render --samples` does not work for LuxCore; set the condition with `exec`:

   ```python
   halt = bpy.context.scene.luxcore.halt
   halt.enable = True
   halt.use_samples, halt.samples = True, 64   # use_samples is on by default (32 samples)
   halt.use_time, halt.time = True, 120        # optional second limit, in seconds
   ```

   With several conditions on, the first one reached stops the render. `halt.use_noise_thresh` adds a noise limit (see below).

2. **Materials.** LuxCore uses its own material node trees. A material with no LuxCore node tree renders as a grey fallback, with only a `Missing node tree` warning in the log, unless `material.luxcore.use_cycles_nodes` is True; then its Blender nodes (Principled BSDF and so on) are translated when rendering. Set the flag on the materials you need; `bpy.ops.luxcore.use_cycles_nodes_everywhere()` sets it on every material that has a node tree. Materials linked from a library without a LuxCore tree use their Blender nodes automatically. Only a limited set of nodes is translated, and no LuxCore node tree is created. Check the render against what you expect. Known gaps:

   - Only the Surface output is translated; the Volume output of Material Output is ignored, so a Principled Volume inside glass is lost.
   - Object Info → Random becomes LuxCore's `objectidnormalized`, which gives each object a different value than Cycles does, so per-object random colors change.
   - LuxCore volume nodes do not accept per-object textures such as Object ID. For per-object volume colors, make one LuxCore material per color and assign it per object.

3. **Lights.** On Blender 5.2.1, a light with `light.luxcore.use_cycles_settings` True fails to export and is left out of the render: the add-on logs `'CyclesLightSettings' object has no attribute 'cast_shadow'` as a warning, and the render itself reports no error. Set the flag to False and use the LuxCore light settings (`light.luxcore.light_unit`, `gain`, `rgb_gain` and so on). The world's `scene.world.luxcore.use_cycles_settings` worked. Spot lights ignore `shadow_soft_size` (warning `Size (soft shadows) not supported by LuxCore spotlights`), so their shadows are sharper than in Cycles. After a render, read the add-on's warnings to catch dropped lights and missing node trees:

   ```python
   import sys
   errorlog = next(m for n, m in sys.modules.items() if n.endswith("blendluxcore.utils.errorlog"))
   result["warnings"] = [(e.obj_name, e.message) for e in errorlog.LuxCoreErrorLog.warnings]
   ```

## Engine and device: `scene.luxcore.config`

| Setting | Default | Values / notes |
|---|---|---|
| `engine` | `PATH` | `PATH`, `BIDIR`. Bidirectional handles caustics better but always renders on the CPU |
| `device` | `CPU` | `CPU`, `OCL`. `OCL` means GPU, also when the add-on uses its CUDA backend |
| `sampler` | `SOBOL` | `SOBOL`, `METROPOLIS`, `RANDOM`; used on the CPU |
| `sampler_gpu` | `SOBOL` | `SOBOL`, `RANDOM`; used instead of `sampler` for PATH on the GPU |
| `light_strategy` | `LOG_POWER` | `LOG_POWER`, `POWER`, `UNIFORM` |
| `use_tiles` | False | Tiled path tracing (PATH only), with its own sampler; `sampler` is ignored |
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
- Each cache has `save_or_overwrite` and `file_path`. Prefer an absolute path in Blender's own path syntax, especially when overwriting an existing cache file.

The settings were checked; how much the caches help was not measured.

## Denoiser: `scene.luxcore.denoiser`

| Setting | Default | Values |
|---|---|---|
| `enabled` | False | |
| `type` | `OIDN` | `OIDN`, `BCD` |
| `filter_spikes` | False | Suppresses fireflies; BCD only, no effect with OIDN |
| `max_memory_MB` | 6000 | OIDN memory limit |

The add-on puts the denoised image in a separate `DENOISED` pass of the Render Layers node. The main image, which `blc render` returns, is not denoised. To get the denoised image, connect that pass to the compositor output. Checked on Blender 5.2.1, where the compositor is a node group in `scene.compositing_node_group`; this replaces the scene's current compositor setup:

```python
import bpy
scene = bpy.context.scene
scene.luxcore.denoiser.enabled = True
scene.render.use_compositing = True
tree = bpy.data.node_groups.new("LuxCore Denoised", "CompositorNodeTree")
tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
layers = tree.nodes.new("CompositorNodeRLayers")
layers.scene = scene
out = tree.nodes.new("NodeGroupOutput")
tree.links.new(layers.outputs["DENOISED"], out.inputs[0])
scene.compositing_node_group = tree
```

Other engines have no `DENOISED` pass. Set `scene.render.use_compositing = False` before rendering the same file with Cycles or EEVEE.

## Other operators

- `bpy.ops.luxcore.use_cycles_settings()`: turns on material compatibility and applies Cycles-style light and world settings. On Blender 5.2.1 the lights it switches over are left out of the render (see Lights above).
- `bpy.ops.luxcore.convert_to_v23()` only upgrades scenes made with LuxCore 2.2 or earlier; it is not a Cycles converter.
