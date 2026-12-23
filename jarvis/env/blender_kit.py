"""Runs INSIDE Blender (blender -b -P blender_kit.py -- job.json): builds a scene from a script, checks it, saves it, renders it.

The script gets `bpy`, `math`, `random`, `Vector` and the small helpers below, so common things come out right first time.
"""
import json
import math
import random  # noqa: F401  (for the scripts)
import sys
import traceback

import bpy
from mathutils import Vector

job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
report = {"ok": False, "error": "", "notes": [], "files": []}


# ── helpers for the scripts ──
def _colour(c):
    if isinstance(c, str):
        c = c.lstrip("#")
        rgb = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        return (*[x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in rgb], 1)
    return (*c[:3], 1)


def _set(node, names, value):
    """Set the first input that this version of Blender has under one of these names."""
    for n in names:
        if n in node.inputs:
            node.inputs[n].default_value = value
            return


def mat(name, colour="#cccccc", metal=0.0, rough=0.5, glass=0.0, glow=0.0, coat=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    _set(b, ["Base Color"], _colour(colour))
    _set(b, ["Metallic"], metal)
    _set(b, ["Roughness"], rough)
    _set(b, ["Transmission Weight", "Transmission"], glass)
    _set(b, ["Coat Weight", "Clearcoat"], coat)
    if glow:
        _set(b, ["Emission Color", "Emission"], _colour(colour))
        _set(b, ["Emission Strength"], glow)
    return m


def _done(name, material, smooth=False, bevel=0.0):
    o = bpy.context.object
    o.name = name
    if material:
        o.data.materials.clear()
        o.data.materials.append(material)
    if bevel:
        b = o.modifiers.new("Bevel", "BEVEL")
        b.width, b.segments = bevel, 3
    if smooth and o.type == "MESH":
        for p in o.data.polygons:
            p.use_smooth = True
    return o


def box(name, size=(1, 1, 1), at=(0, 0, 0), material=None, bevel=0.02, turn=(0, 0, 0)):
    """size and at in metres (at = its middle), turn in degrees."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=at, rotation=[math.radians(a) for a in turn])
    bpy.context.object.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return _done(name, material, bevel=bevel)


def ball(name, radius=0.5, at=(0, 0, 0), material=None):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, location=at, segments=48, ring_count=24)
    return _done(name, material, smooth=True)


def cylinder(name, radius=0.5, height=1, at=(0, 0, 0), material=None, top=None, turn=(0, 0, 0), bevel=0.0):
    """top = radius at the top when it narrows (0 makes a cone)."""
    bpy.ops.mesh.primitive_cone_add(radius1=radius, radius2=radius if top is None else top, depth=height, vertices=64, location=at,
                                    rotation=[math.radians(a) for a in turn])
    return _done(name, material, bevel=bevel)


def ring(name, radius=0.5, thick=0.1, at=(0, 0, 0), material=None, turn=(0, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=thick, location=at, major_segments=64, minor_segments=24,
                                     rotation=[math.radians(a) for a in turn])
    return _done(name, material, smooth=True)


def words(name, text, size=0.5, at=(0, 0, 0), material=None, depth=0.04, turn=(90, 0, 0)):
    bpy.ops.object.text_add(location=at, rotation=[math.radians(a) for a in turn])
    d = bpy.context.object.data
    d.body, d.size, d.extrude, d.bevel_depth = text, size, depth, depth / 6
    d.align_x = d.align_y = "CENTER"
    return _done(name, material)


def spin_shape(name, outline, at=(0, 0, 0), material=None):
    """A vase, glass, bottle or lamp: outline = [(radius, height), ...] turned around the middle."""
    n, verts, faces = 64, [], []
    for k in range(n):
        a = 2 * math.pi * k / n
        verts += [(r * math.cos(a), r * math.sin(a), z) for r, z in outline]
    p = len(outline)
    for k in range(n):
        for i in range(p - 1):
            faces.append((k * p + i, (k + 1) % n * p + i, (k + 1) % n * p + i + 1, k * p + i + 1))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.validate()
    o = bpy.data.objects.new(name, me)
    o.location = at
    bpy.context.collection.objects.link(o)
    bpy.context.view_layer.objects.active = o
    return _done(name, material, smooth=True)


def light(name, at, power=300, size=2.0, colour="#ffffff", target=(0, 0, 0)):
    d = bpy.data.lights.new(name, "AREA")
    d.energy, d.size, d.color = power, size, _colour(colour)[:3]
    o = bpy.data.objects.new(name, d)
    o.location = at
    o.rotation_euler = (Vector(target) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.collection.objects.link(o)
    return o


def sky(colour="#dfe8f2", strength=0.6):
    w = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        _set(bg, ["Color"], _colour(colour))
        _set(bg, ["Strength"], strength)


def extent():
    """The box around everything that's visible: (middle, radius)."""
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in bpy.context.scene.objects if o.type in ("MESH", "CURVE", "FONT", "SURFACE")
           and not o.hide_render and not o.get("ground") for c in o.bound_box]
    if not pts:
        return Vector((0, 0, 0)), 1.0
    lo, hi = (Vector([f(p[i] for p in pts) for i in range(3)]) for f in (min, max))
    return (lo + hi) / 2, max(0.05, (hi - lo).length / 2)


def studio(floor="#e9e9ec"):
    """Floor, soft key, fill and rim light, sized to the scene. Call it after building."""
    mid, r = extent()
    bpy.context.view_layer.update()
    low = min((o.matrix_world @ Vector(c)).z for o in bpy.context.scene.objects if o.type == "MESH" for c in o.bound_box)
    bpy.ops.mesh.primitive_plane_add(size=r * 60, location=(mid.x, mid.y, low))
    g = _done("Floor", mat("Floor", floor, rough=0.6))
    g["ground"] = True
    for n, (x, y, z), p, s in (("Key", (-2.2, -2.4, 2.6), 160, 1.6), ("Fill", (2.8, -1.8, 1.4), 50, 2.4), ("Rim", (1.2, 2.8, 2.4), 110, 1.2)):
        light(n, mid + Vector((x, y, z)) * r, p * r * r, s * r, target=mid)
    sky("#eef2f7", 0.35)


def camera(at=None, target=None, lens=50, angle=35, height=22, room=1.15):
    """Aims by itself so that everything fits. angle = around the scene, height = up, both in degrees."""
    mid, r = extent()
    t = Vector(target) if target is not None else mid
    if at is None:
        a, h = math.radians(angle - 90), math.radians(height)
        sc = bpy.context.scene.render
        wide = 2 * math.atan(18 / lens)
        half = min(wide, 2 * math.atan(math.tan(wide / 2) * sc.resolution_y / sc.resolution_x)) / 2
        at = t + Vector((math.cos(a) * math.cos(h), math.sin(a) * math.cos(h), math.sin(h))) * (r * room / math.sin(half))
    d = bpy.data.cameras.new("Camera")
    d.lens, d.clip_end = lens, max(1000, r * 100)
    o = bpy.data.objects.new("Camera", d)
    o.location = at
    o.rotation_euler = (t - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.collection.objects.link(o)
    bpy.context.scene.camera = o
    return o


def animate(o, what, frames):
    """what = location, rotation_euler or scale; frames = {frame: value} (rotation in degrees)."""
    for f, v in sorted(frames.items()):
        setattr(o, what, [math.radians(a) for a in v] if what == "rotation_euler" else v)
        o.keyframe_insert(data_path=what, frame=f)
    sc = bpy.context.scene
    sc.frame_end = max(sc.frame_end if sc.get("kit_anim") else 1, max(frames))
    sc["kit_anim"] = True


# ── rendering ──
def setup(width, height, samples):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"                    # on the processor: works the same on every laptop
    sc.cycles.device = "CPU"
    sc.cycles.samples = samples
    sc.cycles.use_adaptive_sampling = True
    try:
        sc.cycles.use_denoising, sc.cycles.denoiser = True, "OPENIMAGEDENOISE"
    except Exception as e:
        report["notes"].append(f"no denoiser: {e}")
    sc.cycles.max_bounces = 8
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = width, height, 100
    sc.render.threads_mode, sc.render.threads = "FIXED", job.get("threads", 3)
    sc.render.image_settings.file_format = "PNG"


def main():
    sc = None
    if job.get("base"):
        bpy.ops.wm.open_mainfile(filepath=job["base"])
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = job.get("width", 640), job.get("height", 360)
    if job.get("script"):
        space = {k: v for k, v in globals().items() if k in ("mat", "box", "ball", "cylinder", "ring", "words", "spin_shape", "light", "sky", "extent",
                                                             "studio", "camera", "animate", "bpy", "math", "random", "Vector")}
        space["__name__"] = "scene"
        try:
            exec(compile(job["script"], "scene.py", "exec"), space)
        except Exception as e:
            at = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == "scene.py"]
            src = job["script"].splitlines()
            line = at[-1] if at else getattr(e, "lineno", 0) or 0
            report["error"] = f"line {line}: {src[line - 1].strip() if 0 < line <= len(src) else ''}\n{type(e).__name__}: {e}"
            return
    sc = bpy.context.scene
    solid = [o for o in sc.objects if o.type in ("MESH", "CURVE", "FONT", "SURFACE")]
    if not solid:
        report["error"] = "the scene is empty: nothing was built"
        return
    if not any(o.type == "LIGHT" for o in sc.objects) and not any("glow" in m.name.lower() for m in bpy.data.materials):
        studio()
        report["notes"].append("there was no light, so studio light and a floor were added")
    if not sc.camera:
        camera()
        report["notes"].append("there was no camera, so one was aimed at everything")
    bare = [o.name for o in solid if not o.data.materials]
    if bare:
        report["notes"].append("no material on: " + ", ".join(bare[:8]))
    mid, r = extent()
    report.update(objects=[o.name for o in solid][:60], count=len(solid), size=round(r * 2, 3), frames=[sc.frame_start, sc.frame_end] if sc.get("kit_anim")
                  or any(o.animation_data for o in sc.objects) else [1, 1], version=bpy.app.version_string)
    if job.get("blend"):
        bpy.ops.wm.save_as_mainfile(filepath=job["blend"])
        report["files"].append(job["blend"])
    if job.get("export"):
        out = job["export"]
        if out.endswith(".glb"):
            bpy.ops.export_scene.gltf(filepath=out, export_apply=True)
        elif out.endswith(".stl"):
            bpy.ops.wm.stl_export(filepath=out)
        elif out.endswith(".obj"):
            bpy.ops.wm.obj_export(filepath=out)
        else:
            bpy.ops.wm.usd_export(filepath=out)
        report["files"].append(out)
    if job.get("picture") or job.get("frames_to"):
        setup(job.get("width", 640), job.get("height", 360), job.get("samples", 32))
        if job.get("picture"):
            if job.get("frame"):
                sc.frame_set(int(job["frame"]))
            sc.render.filepath = job["picture"]
            bpy.ops.render.render(write_still=True)
            report["files"].append(job["picture"])
        else:
            step = max(1, int(job.get("step", 1)))
            for n, f in enumerate(range(sc.frame_start, sc.frame_end + 1, step), 1):
                sc.frame_set(f)
                sc.render.filepath = f"{job['frames_to']}/{n:05d}.png"
                bpy.ops.render.render(write_still=True)
            report["files"].append(job["frames_to"])
    report["ok"] = True


try:
    main()
except Exception as e:
    report["error"] = f"{type(e).__name__}: {e}\n{traceback.format_exc()[-600:]}"
json.dump(report, open(job["report"], "w", encoding="utf-8"))
