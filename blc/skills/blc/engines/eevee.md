# EEVEE settings

Engine id `BLENDER_EEVEE` on Blender 5.x (`BLENDER_EEVEE_NEXT` on 4.2–4.x; `blc render --engine eevee` picks the right one). Settings live in `bpy.context.scene.eevee` unless noted. Checked on Blender 5.2.1; on other versions, list the group first (see "Render engines" in SKILL.md).

EEVEE needs a GPU even in a background instance. It cannot bake textures; use Cycles for that.

Enum values that look like numbers are strings: `scene.eevee.volumetric_tile_size = "4"`, not `4`.

## Sampling

| Setting | Default | Notes |
|---|---|---|
| `taa_render_samples` | 64 | What `blc render --samples` sets |
| `taa_samples` | 16 | Viewport, 0 = unlimited |

## Ray tracing and global illumination

| Setting | Default | Values / notes |
|---|---|---|
| `use_raytracing` | False | Ray-traced reflections and refraction |
| `ray_tracing_method` | `SCREEN` | `PROBE`, `SCREEN` |
| `ray_tracing_options.resolution_scale` | `"2"` | `"1"`, `"2"`, `"4"`, `"8"`, `"16"`; lower = sharper and slower |
| `ray_tracing_options.trace_max_roughness` | 0.5 | Rougher surfaces are not ray traced; they use the fast GI approximation if `use_fast_gi` is on, light probes otherwise |
| `ray_tracing_options.use_denoise` | True | |
| `use_fast_gi` | | Fast GI approximation for the surfaces above `trace_max_roughness`. There is no `use_gtao` in 5.x; ambient occlusion only is a `fast_gi_method` option |
| `fast_gi_method` | `GLOBAL_ILLUMINATION` | `AMBIENT_OCCLUSION_ONLY`, `GLOBAL_ILLUMINATION` |
| `fast_gi_resolution` | `"2"` | `"1"`…`"16"` |
| `fast_gi_ray_count`, `fast_gi_step_count` | 2, 8 | |

## Shadows

| Setting | Default | Values |
|---|---|---|
| `use_shadows` | True | |
| `shadow_ray_count` | 1 | 1–4, softer and cleaner soft shadows |
| `shadow_step_count` | 6 | 1–16 |
| `shadow_resolution_scale` | 1.0 | 0–1 |
| `shadow_pool_size` | `"512"` | `"16"`…`"2048"` (MB) |

## Volumes

| Setting | Default | Values / notes |
|---|---|---|
| `volumetric_tile_size` | `"8"` | `"1"`, `"2"`, `"4"`, `"8"`, `"16"`; smaller is finer and slower |
| `volumetric_samples` | 64 | 1–256 |
| `use_volumetric_shadows`, `volumetric_shadow_samples` | False, 16 | |
| `use_volume_custom_range`, `volumetric_start`, `volumetric_end` | False, 0.1, 100 | The range is used only when `use_volume_custom_range` is True |

## Clamping and motion blur

- `clamp_surface_direct`, `clamp_surface_indirect`, `clamp_volume_direct`, `clamp_volume_indirect` (0 = off), `light_threshold`.
- Motion blur is switched on in `scene.render.use_motion_blur` with `scene.render.motion_blur_shutter`; `scene.eevee.motion_blur_steps` sets its quality. There is no `scene.eevee.use_motion_blur`.

## Material settings for EEVEE

On a `bpy.types.Material`:

| Setting | Default | Values / notes |
|---|---|---|
| `surface_render_method` | `DITHERED` | `DITHERED`, `BLENDED` (sorted transparency, no ray tracing). Use it instead of the deprecated `blend_method` |
| `use_transparency_overlap` | True | |
| `use_transparent_shadow` | True | |
| `use_raytrace_refraction` | False | Needs `scene.eevee.use_raytracing` and `surface_render_method = "DITHERED"` |
| `thickness_mode` | `SPHERE` | `SPHERE`, `SLAB` |
