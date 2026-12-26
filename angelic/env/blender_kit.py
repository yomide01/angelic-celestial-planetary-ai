"""Runs INSIDE Blender (blender -b -P blender_kit.py -- job.json): builds a scene from a script, checks it, saves it, renders it.

The script gets `bpy`, `math`, `random`, `Vector` and the small helpers below, so common things come out right first time. The scripts are
written by a language model: the helpers take what is obviously meant (color=, 'red', size=2, position=) and say in a note what they ignored.
"""
import functools
import inspect
import json
import math
import random
import re
import sys
import traceback

import bpy
from mathutils import Vector

job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
report = {"ok": False, "error": "", "notes": [], "files": []}
SOLID = ("MESH", "CURVE", "FONT", "SURFACE")
before: set = set()             # names of what was in the scene before this script (keep=true)
early: dict = {}                # studio() or camera() called while the scene was still being built: done again at the end


# ── what a script may say, and what it means ──
COLOURS = {k: v for k, v in (x.split(":") for x in (
    "white:#f4f4f2 black:#0b0b0c grey:#808080 gray:#808080 silver:#c4c7cc charcoal:#2b2d31 red:#d02a22 crimson:#b0122b maroon:#6d1420 pink:#f29ab2 "
    "rose:#d9667f coral:#f2705a salmon:#f08a74 orange:#ee7a1c amber:#f5a623 yellow:#f5cb2e gold:#d9a441 mustard:#cf9a2b cream:#f5ecd7 ivory:#f6f1e3 "
    "beige:#dccbb0 tan:#c8a27a sand:#d9c39a brown:#6f4527 chocolate:#4a2b18 wood:#8a5a34 oak:#b5854f walnut:#5c3a21 pine:#d2a56d mahogany:#5a2418 "
    "terracotta:#b5593a brick:#9c4a34 copper:#c0714a bronze:#a5733c brass:#c9a25a green:#2f8f3e lime:#9acb2c olive:#6d7034 sage:#9aa88a mint:#a8dcc0 "
    "emerald:#12805a forest:#1f4d2c leaf:#3f7d33 teal:#17807f turquoise:#35b8b0 cyan:#22b8d4 sky:#87bde8 blue:#2459c4 navy:#17264f indigo:#3a2f86 "
    "purple:#6d3aa8 violet:#7f4fc0 lavender:#b9a7dc magenta:#c22e92 steel:#aab0b8 chrome:#d8dade concrete:#a3a29d stone:#9a958c marble:#ece9e4 "
    "glass:#ffffff water:#cfe6ee leather:#6b3d22 fabric:#a9a39a skin:#d6a07c").split())}
METALS = {"gold": 0.22, "brass": 0.25, "copper": 0.28, "bronze": 0.35, "steel": 0.3, "chrome": 0.06, "silver": 0.2, "metal": 0.35, "iron": 0.5,
          "aluminium": 0.35, "aluminum": 0.35}
PATTERNS = {"wood": "wood oak walnut pine mahogany plank timber bamboo", "stone": "stone marble concrete rock plaster brick terracotta",
            "cloth": "fabric cloth sofa couch cushion pillow rug carpet wool linen cotton velvet curtain blanket towel upholstery throw"}
SAME = {"color": "colour", "base_color": "colour", "position": "at", "location": "at", "loc": "at", "pos": "at", "center": "at", "centre": "at",
        "rotation": "turn", "rot": "turn", "rotate": "turn", "rotation_euler": "turn", "dimensions": "size", "dims": "size", "mat": "material",
        "r": "radius", "major_radius": "radius", "radius1": "radius", "radius_bottom": "radius", "bottom_radius": "radius", "bottom": "radius",
        "h": "height", "radius2": "top", "radius_top": "top", "top_radius": "top", "metallic": "metal", "metalness": "metal", "roughness": "rough",
        "transmission": "glass", "emission": "glow", "emission_strength": "glow", "emit": "glow", "clearcoat": "coat", "energy": "power",
        "strength": "power", "intensity": "power", "brightness": "power", "thickness": "thick", "tube": "thick", "minor_radius": "thick",
        "look_at": "target", "aim": "target", "focus": "target", "focal_length": "lens", "text_body": "text", "body": "text", "extrude": "depth",
        "bevel_width": "bevel", "rounding": "bevel", "points": "outline", "profile": "outline", "type": "kind", "keyframes": "frames",
        "property": "what", "path": "what", "data_path": "what", "obj": "o", "object": "o", "texture": "pattern", "floor_colour": "floor",
        "floor_color": "floor"}
SURFACE = ("colour", "metal", "rough", "glass", "glow", "coat", "pattern")


def note(text):
    if text not in report["notes"] and len(report["notes"]) < 12:
        report["notes"].append(text)


def _three(v, what, flat=None):
    """A place, size or turn as three numbers: also from one number, two numbers, a Vector or an object."""
    if hasattr(v, "matrix_world"):
        bpy.context.view_layer.update()
        return tuple(v.matrix_world.translation)
    if isinstance(v, (int, float)):
        return {"size": (v, v, v), "turn": (0, 0, v)}.get(what, (0, 0, v))
    try:
        v = [float(x) for x in v]
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be three numbers like (1, 2, 0.5), not {v!r}") from None
    if len(v) == 2:
        v.append(min(v) if what == "size" else 0)
    if len(v) != 3:
        raise ValueError(f"{what} must be three numbers, not {len(v)}")
    return tuple(v)


def easy(f):
    """Lets a helper be called the way it's obviously meant: other names for the same thing, a colour instead of a material, no name."""
    takes = list(inspect.signature(f).parameters)

    @functools.wraps(f)
    def g(*a, **k):
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if takes[0] == "name" and (a and not isinstance(a[0], str) or not a and "name" not in k):
            a = (f.__name__.capitalize(), *a)
        if len(a) > len(takes):
            note(f"{f.__name__} takes only ({', '.join(takes)}): the rest was ignored")
            a = a[:len(takes)]
        given, surface, lost = dict(zip(takes, a)), {}, []
        if "diameter" in k and "radius" in takes:
            k["radius"] = k.pop("diameter") / 2
        if f.__name__ == "box" and "size" not in k and any(n in k for n in ("width", "length", "depth", "height")):
            old = _three(given.pop("size", 1), "size")
            k["size"] = (k.pop("width", k.pop("length", old[0])), k.pop("depth", k.pop("length", old[1])), k.pop("height", old[2]))
        for n, v in k.items():
            right = n if n in takes else SAME.get(n.lower(), n.lower())
            if right == "colour" and "floor" in takes:
                right = "floor"
            if right in takes:
                given[right] = v
            elif right in SURFACE and "material" in takes:
                surface[right] = v
            else:
                lost.append(n)
        if lost:
            note(f"{f.__name__} doesn't know {', '.join(lost)}: ignored (it takes {', '.join(takes)})")
        if surface and given.get("material") is None:
            given["material"] = mat(f"{given.get('name')} surface", **surface)
        for n in ("at", "turn", "target"):
            if given.get(n) is not None:
                given[n] = _three(given[n], n)
        return f(**given)
    return g


def _colour(c):
    """'#d9342b', '#d33', 'red', 'dark blue', (0.8, 0.2, 0.1) or (217, 52, 43) as Blender's own numbers."""
    if isinstance(c, str):
        t = c.strip().lower()
        nums = re.findall(r"[\d.]+", t) if t.startswith(("rgb", "(")) else []
        if len(nums) >= 3:
            return _colour([float(x) for x in nums])
        if re.fullmatch(r"(#|0x)?([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})", t) and t not in COLOURS:
            t = re.sub("^(#|0x)", "", t)
            t = "".join(x * 2 for x in t) if len(t) == 3 else t
        else:
            parts = re.sub(r"[_-]", " ", t).split()
            name = next((w for w in reversed(parts) if w in COLOURS), None) or next((n for n in COLOURS if t.endswith(n)), None)
            if not name:
                note(f"I don't know the colour '{c}', so it's grey: use #rrggbb")
            k = 0.5 if "dark" in t or "deep" in t else 1
            pale = 0.45 if re.search("light|pale|soft|pastel", t) else 0
            t = "".join(f"{int((int(COLOURS[name or 'grey'][i:i + 2], 16) * k) * (1 - pale) + 255 * pale):02x}" for i in (1, 3, 5))
        c = [int(t[i:i + 2], 16) for i in (0, 2, 4)]
        return (*_linear(c), 1)
    c = [float(x) for x in c][:3]
    if len(c) < 3:
        raise ValueError("a colour is '#rrggbb', a name like 'red', or three numbers")
    return (*_linear(c), 1) if max(c) > 1 else (*c, 1)


def _linear(c):
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in (min(255, max(0, v)) / 255 for v in c)]


def _set(node, names, value):
    """Set the first input that this version of Blender has under one of these names."""
    for n in names:
        if n in node.inputs:
            node.inputs[n].default_value = value
            return


def _pattern(m, b, kind, colour):
    """A little life in the surface: grain in wood, weave in cloth, clouds in stone. Made from numbers, so it costs almost nothing."""
    nt = m.node_tree
    new, join = nt.nodes.new, nt.links.new
    place, noise, mix = new("ShaderNodeTexCoord"), new("ShaderNodeTexNoise"), new("ShaderNodeMix")
    mix.data_type = "RGBA"
    pins = [i for i in mix.inputs if i.type == "RGBA"]
    dark, pale = {"wood": (0.62, 1.3), "stone": (0.7, 1.12), "cloth": (0.78, 1.12)}[kind]
    pins[0].default_value = (*[min(1, x * dark) for x in colour[:3]], 1)
    pins[1].default_value = (*[min(1, x * pale) for x in colour[:3]], 1)
    where = place.outputs["Object"]
    if kind == "wood":                          # the grain runs along each part's longest side (its own "grain", set in _done)
        own, times = new("ShaderNodeAttribute"), new("ShaderNodeVectorMath")
        own.attribute_type, own.attribute_name, times.operation = "OBJECT", "grain", "MULTIPLY"
        join(where, times.inputs[0])
        join(own.outputs["Vector"], times.inputs[1])
        where = times.outputs["Vector"]
    join(where, noise.inputs["Vector"])
    _set(noise, ["Scale"], {"wood": 1.0, "stone": 5.0, "cloth": 160.0}[kind])
    _set(noise, ["Detail"], {"wood": 4.0, "stone": 8.0, "cloth": 1.0}[kind])
    spread = new("ShaderNodeMapRange")
    for n, v in (("From Min", 0.3), ("From Max", 0.7)):
        _set(spread, [n], v)
    join(noise.outputs[0], spread.inputs["Value"])
    join(spread.outputs[0], mix.inputs[0])
    join(next(o for o in mix.outputs if o.type == "RGBA"), b.inputs["Base Color"])
    if kind == "cloth":
        bump = new("ShaderNodeBump")
        _set(bump, ["Strength"], 0.35)
        _set(bump, ["Distance"], 0.003)
        join(noise.outputs[0], bump.inputs["Height"])
        join(bump.outputs[0], b.inputs["Normal"])
        _set(b, ["Sheen Weight"], 0.25)


# ── helpers for the scripts ──
@easy
def mat(name, colour=None, metal=None, rough=None, glass=0.0, glow=0.0, coat=0.0, pattern=None):
    """colour can be left out when the name says it ('Red', 'Oak', 'Brass'). pattern = wood, stone, cloth or none; also taken from the name."""
    told = re.findall("[a-z]+", str(name).lower())
    if colour is None:
        colour = name if str(name).startswith("#") or any(w in COLOURS for w in told) else "#cccccc"
        if metal is None and any(w in METALS for w in told):
            metal = 1.0
            rough = next(METALS[w] for w in told if w in METALS) if rough is None else rough
        if not glass and "glass" in told:
            glass, rough = 1.0, 0.03 if rough is None else rough
    kind = next((k for k, w in PATTERNS.items() if set(told) & set(w.split())), None) if pattern is None else {"fabric": "cloth", "marble": "stone"}.get(
        str(pattern).lower(), str(pattern).lower())
    rough = rough if rough is not None else 0.85 if kind == "cloth" else 0.5
    m = bpy.data.materials.new(name)
    if not m.node_tree:
        m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    rgb = _colour(colour)
    m.diffuse_color = rgb
    _set(b, ["Base Color"], rgb)
    _set(b, ["Metallic"], float(metal or 0))
    _set(b, ["Roughness"], float(rough))
    _set(b, ["Transmission Weight", "Transmission"], float(glass))
    _set(b, ["Coat Weight", "Clearcoat"], float(coat))
    if glow:
        _set(b, ["Emission Color", "Emission"], rgb)
        _set(b, ["Emission Strength"], float(glow))
    if kind in PATTERNS and not (glow or glass or metal):
        _pattern(m, b, kind, rgb)
    return m


def _material(m):
    """A material, or the name or colour of one."""
    if m is None or isinstance(m, bpy.types.Material):
        return m
    if isinstance(m, str) and m in bpy.data.materials:
        return bpy.data.materials[m]
    if isinstance(m, str):
        return mat(m)
    return mat("Colour " + str(tuple(round(float(x), 2) for x in m)), m) if isinstance(m, (tuple, list)) else None


def _done(name, material, smooth=False, bevel=0.0):
    o = bpy.context.object
    if name in before:                      # built again with keep=true: the new one takes the old one's place
        before.discard(name)
        if name in bpy.data.objects:
            bpy.data.objects.remove(bpy.data.objects[name])
    o.name = name
    material = _material(material)
    if material:
        o.data.materials.clear()
        o.data.materials.append(material)
    if o.type == "MESH":
        size = [max(p) - min(p) for p in zip(*(v.co for v in o.data.vertices))]
        long = size.index(max(size))
        o["grain"] = [1.6 if i == long else 22.0 for i in range(3)]
        for p in o.data.polygons:
            p.use_smooth = smooth or bevel > 0
        if bevel:
            b = o.modifiers.new("Bevel", "BEVEL")
            b.width, b.segments, b.harden_normals = min(bevel, min(size) * 0.45), 3, True
    return o


def _turn(turn):
    return [math.radians(a) for a in turn]


@easy
def box(name, size=(1, 1, 1), at=(0, 0, 0), material=None, bevel=0.01, turn=(0, 0, 0)):
    """size and at in metres (at = its middle), turn in degrees."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=at, rotation=_turn(turn))
    o = bpy.context.object
    size = [abs(x) or 0.001 for x in _three(size, "size")]
    for v in o.data.vertices:
        v.co = [c * k for c, k in zip(v.co, size)]
    return _done(name, material, bevel=float(bevel or 0))


@easy
def ball(name, radius=0.5, at=(0, 0, 0), material=None, size=None, turn=(0, 0, 0)):
    """size = (x, y, z) across instead of radius, for an egg or a cushion."""
    if not isinstance(radius, (int, float)):
        radius, size = 0.5, radius
    size = _three(size, "size") if size is not None else (radius * 2,) * 3
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.5, location=at, segments=48, ring_count=24, rotation=_turn(turn))
    for v in bpy.context.object.data.vertices:
        v.co = [c * k for c, k in zip(v.co, size)]
    return _done(name, material, smooth=True)


@easy
def cylinder(name, radius=0.5, height=1, at=(0, 0, 0), material=None, top=None, turn=(0, 0, 0), bevel=0.0):
    """top = radius at the top when it narrows (0 makes a cone)."""
    bpy.ops.mesh.primitive_cone_add(radius1=radius, radius2=radius if top is None else top, depth=height, vertices=64, location=at, rotation=_turn(turn))
    o = _done(name, material, bevel=bevel)
    if not bevel:                           # round sides, sharp edges
        for p in o.data.polygons:
            p.use_smooth = len(p.vertices) < 5
        o.data.set_sharp_from_angle(angle=math.radians(50))
    return o


@easy
def ring(name, radius=0.5, thick=0.1, at=(0, 0, 0), material=None, turn=(0, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=thick, location=at, major_segments=64, minor_segments=24, rotation=_turn(turn))
    return _done(name, material, smooth=True)


@easy
def words(name, text=None, size=0.5, at=(0, 0, 0), material=None, depth=0.04, turn=(90, 0, 0)):
    bpy.ops.object.text_add(location=at, rotation=_turn(turn))
    d = bpy.context.object.data
    size = size if isinstance(size, (int, float)) else max(size)
    d.body, d.size, d.extrude, d.bevel_depth = str(name if text is None else text), size, depth, min(depth / 6, size / 60)
    d.align_x = d.align_y = "CENTER"
    return _done(name, material)


def _curve(outline):
    """The outline with soft bends drawn as curves; real corners (more than about 55 degrees) stay corners."""
    p = [Vector((float(r), float(z))) for r, z in outline]
    p = [a for i, a in enumerate(p) if not i or (a - p[i - 1]).length > 1e-6]

    def lean(i, piece):
        if 0 < i < len(p) - 1 and (p[i] - p[i - 1]).angle(p[i + 1] - p[i]) < math.radians(55):
            return (p[i + 1] - p[i - 1]).normalized() * piece.length
        return piece
    out = p[:1]
    for i in range(len(p) - 1):
        piece = p[i + 1] - p[i]
        a, b = lean(i, piece), lean(i + 1, piece)
        steps = 1 if (a - piece).length + (b - piece).length < piece.length * 0.02 else 6
        for k in range(1, steps + 1):
            t = k / steps
            v = p[i] * (2 * t**3 - 3 * t**2 + 1) + a * (t**3 - 2 * t**2 + t) + p[i + 1] * (3 * t**2 - 2 * t**3) + b * (t**3 - t**2)
            out.append(Vector((max(0.0, v.x), v.y)))
    return out


@easy
def spin_shape(name, outline=((0.1, 0), (0.1, 0.2)), at=(0, 0, 0), material=None):
    """A vase, glass, bottle or lamp: outline = [(radius, height), ...] turned around the middle."""
    outline = _curve(outline)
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
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    _done(name, material, smooth=True)
    me.set_sharp_from_angle(angle=math.radians(50))
    return o


@easy
def light(name, at=(2, -2, 3), power=300, size=2.0, colour="#ffffff", target=(0, 0, 0), kind="AREA"):
    kind = next((x for x in ("SUN", "POINT", "SPOT") if x in str(kind).upper()), "AREA")
    d = bpy.data.lights.new(name, kind)
    size = size if isinstance(size, (int, float)) else max(size)
    d.energy = min(power, 8) if kind == "SUN" else power            # a sun is measured differently: 3 is a clear day
    d.color = _colour(colour)[:3]
    if kind == "AREA":
        d.size = size
    elif kind != "SUN":
        d.shadow_soft_size = min(size, 0.25) if size == 2.0 else size
    if name in before and name in bpy.data.objects:
        before.discard(name)
        bpy.data.objects.remove(bpy.data.objects[name])
    o = bpy.data.objects.new(name, d)
    o.location = at
    o.rotation_euler = (Vector(target) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.collection.objects.link(o)
    return o


@easy
def sky(colour="#dfe8f2", power=0.6):
    w = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = w
    if not w.node_tree:
        w.use_nodes = True
    bg = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        _set(bg, ["Color"], _colour(colour))
        _set(bg, ["Strength"], power)


def _solids():
    bpy.context.view_layer.update()
    return [o for o in bpy.context.scene.objects if o.type in SOLID and not o.hide_render]


def _corners(o):
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])


def _is_ground(o, all_of):
    """A floor or a field much larger than what stands on it: no reason to stand far away."""
    if o.get("ground"):
        return True
    lo, hi = _corners(o)
    wide = max(hi.x - lo.x, hi.y - lo.y)
    if hi.z - lo.z > 0.05 * wide:
        return False
    rest = [_corners(x) for x in all_of if x != o and not x.get("ground")]
    if not rest:
        return False
    span = max(max(b[i] for _, b in rest) - min(a[i] for a, _ in rest) for i in range(3))
    return wide > 6 * span


def _moving():
    return [o for o in bpy.context.scene.objects if o.animation_data and o.animation_data.action]


def _points():
    every, sc = _solids(), bpy.context.scene
    here = [o for o in every if not _is_ground(o, every)]
    pts = [o.matrix_world @ Vector(c) for o in here for c in o.bound_box]
    if _moving():                               # everywhere the moving things will be, so they stay in the picture
        now = sc.frame_current
        for k in range(9):
            sc.frame_set(round(sc.frame_start + (sc.frame_end - sc.frame_start) * k / 8))
            pts += [o.matrix_world @ Vector(c) for o in here for c in o.bound_box]
        sc.frame_set(now)
    return pts


def extent():
    """The box around everything that's visible: (middle, radius)."""
    pts = _points()
    if not pts:
        return Vector((0, 0, 0)), 1.0
    lo, hi = (Vector([f(p[i] for p in pts) for i in range(3)]) for f in (min, max))
    return (lo + hi) / 2, max(0.05, (hi - lo).length / 2)


def _wall_between(spot, mid, r):
    """Is there a wall between this light and the scene?"""
    way = mid - spot
    hit, _, _, _, o, _ = bpy.context.scene.ray_cast(bpy.context.evaluated_depsgraph_get(), spot, way.normalized(), distance=way.length * 0.98)
    if not hit:
        return False
    d = sorted(o.dimensions)
    return d[1] > r * 0.7 and d[0] < d[1] * 0.15


@easy
def studio(floor="#d9dade"):
    """Floor, soft key, fill and rim light, sized to the scene. Call it after building."""
    for o in [o for o in bpy.context.scene.objects if o.get("studio")]:         # once is enough: twice would be twice as bright
        bpy.data.objects.remove(o)
    mid, r = extent()
    every = _solids()
    early["studio"] = (floor, len(every))
    if every and not any(_is_ground(o, every) for o in every):
        ends = {o.name: (_corners(o)[0].z, _corners(o)[1].z) for o in every}
        low = min(a for a, _ in ends.values())
        sunk = [n for n, (a, _) in ends.items() if a < -0.01]
        if sunk and sum(abs(a) < 0.01 for a, _ in ends.values()) >= 2 and all(ends[n][1] > 0.01 for n in sunk):
            low = 0.0
            note("goes through the floor: " + ", ".join(sunk[:6]) + " (at is the middle, so z = half its height)")
        bpy.ops.mesh.primitive_plane_add(size=r * 60, location=(mid.x, mid.y, low - 0.0005))
        g = _done("Floor", mat("Studio ground", floor, rough=0.55, pattern="none"))
        g["ground"] = g["studio"] = True
    for n, (x, y, z), p, s in (("Key", (-2.2, -2.4, 2.6), 210, 0.9), ("Fill", (2.8, -1.8, 1.4), 32, 2.4), ("Rim", (1.2, 2.8, 2.4), 130, 1.0)):
        spot = mid + Vector((x, y, z)) * r
        if _wall_between(spot, mid, r):         # in a room the light comes from the open side
            spot = next((q for q in (mid + Vector((-x, y, z)) * r, mid + Vector((x * 0.3, -1.6, 3)) * r) if not _wall_between(q, mid, r)), spot)
        light(n, spot, p * r * r, s * r, "#fff3e4" if n == "Key" else "#e6eeff", target=mid)["studio"] = True
    sky("#e8eef6", 0.28)


@easy
def camera(at=None, target=None, lens=50, angle=35, height=22, room=1.12):
    """Aims by itself so that everything fits. angle = around the scene, height = up, both in degrees."""
    mid, r = extent()
    if at is None and target is None:
        early["camera"] = ({"lens": lens, "angle": angle, "height": height, "room": room}, len(_solids()), len(_moving()))
    t = Vector(target) if target is not None else mid
    if at is None:
        a, h = math.radians(angle - 90), math.radians(max(-89, min(89, height)))
        out = Vector((math.cos(a) * math.cos(h), math.sin(a) * math.cos(h), math.sin(h)))
        side = Vector((-math.sin(a), math.cos(a), 0))
        up = out.cross(side)
        sc = bpy.context.scene.render
        x, y = sc.resolution_x, sc.resolution_y
        wide, tall = 18 / lens * min(1, x / y), 18 / lens * min(1, y / x)
        pts, away = _points(), 5
        for _ in range(6 if pts else 0):
            # just far enough for every corner of every part to be inside the picture
            away = max(max(abs((p - t).dot(side)) / wide, abs((p - t).dot(up)) / tall) * room + (p - t).dot(out) for p in pts)
            if target is not None:
                break
            for way in (side, up):              # and as much room on one side as on the other
                seen = [(p - t).dot(way) / max(0.01, away - (p - t).dot(out)) for p in pts]
                t = t + way * (max(seen) + min(seen)) / 2 * away * 0.8
        at = t + out * max(away, r * 0.2)
    for o in [o for o in bpy.context.scene.objects if o.type == "CAMERA" and o.get("kit")]:
        bpy.data.objects.remove(o)
    d = bpy.data.cameras.new("Camera")
    d.lens, d.clip_start, d.clip_end = lens, min(0.1, r * 0.05), max(1000, r * 100)
    o = bpy.data.objects.new("Camera", d)
    o["kit"] = True
    o.location = at
    o.rotation_euler = (t - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.collection.objects.link(o)
    bpy.context.scene.camera = o
    return o


@easy
def animate(o, what="location", frames=None):
    """what = location, rotation_euler or scale; frames = {frame: value} (rotation in degrees)."""
    if isinstance(o, str):
        if o not in bpy.data.objects:
            raise ValueError(f"there's no object called '{o}'. There are: {_names()}")
        o = bpy.data.objects[o]
    what = {"rotation": "rotation_euler", "turn": "rotation_euler", "rotate": "rotation_euler", "at": "location", "position": "location",
            "size": "scale"}.get(str(what).lower(), what)
    if isinstance(what, dict):
        what, frames = "location", what
    if not frames:
        raise ValueError("animate needs frames, like {1: (0, 0, 0), 48: (2, 0, 0)}")
    steps = sorted((int(float(f)), v) for f, v in (frames.items() if isinstance(frames, dict) else frames))
    if o.name in before and o.animation_data and o.animation_data.action:       # moved in an earlier script: these moves replace those
        for bag in [b for y in o.animation_data.action.layers for s in y.strips for b in s.channelbags]:
            for c in [c for c in bag.fcurves if c.data_path == what]:
                bag.fcurves.remove(c)
    for f, v in steps:
        if what in ("location", "scale", "rotation_euler"):
            v = _three(v, {"scale": "size", "rotation_euler": "turn"}.get(what, "at"))
        setattr(o, what, _turn(v) if what == "rotation_euler" else v)
        o.keyframe_insert(data_path=what, frame=f)
    sc = bpy.context.scene
    sc.frame_end = max(sc.frame_end if sc.get("kit_anim") else 1, steps[-1][0])
    sc.frame_set(sc.frame_start)
    sc["kit_anim"] = True


def _names():
    return ", ".join(o.name for o in bpy.context.scene.objects)[:300]


def _hint(e):
    """What to do about an error that Blender words for programmers."""
    t = str(e)
    if isinstance(e, KeyError) and "not found" in t:
        return (f" (objects: {_names()}. In a material's inputs the names are now Transmission Weight, Coat Weight, Emission Color, Emission Strength, "
                "Specular IOR Level)")
    if "context is incorrect" in t or "poll()" in t:
        return (" (there's no window here: first bpy.context.view_layer.objects.active = obj and obj.select_set(True); operators for the 3D view or "
                "the UI can't be used)")
    if isinstance(e, NameError):
        return " (ready to use: mat, box, ball, cylinder, ring, words, spin_shape, light, sky, studio, camera, animate, bpy, math, random, Vector)"
    return ""


def _loose():
    """Parts that touch nothing: usually a mistake in a height."""
    every = [(o.name, *_corners(o)) for o in _solids()]
    gap = 0.012
    return [n for n, a, b in every if len(every) > 2 and not any(m != n and all(a[i] - gap <= d[i] and c[i] - gap <= b[i] for i in range(3))
                                                                  for m, c, d in every)]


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
    sc.cycles.max_bounces, sc.cycles.diffuse_bounces, sc.cycles.caustics_reflective = 8, 3, False
    try:                                            # Blender's plain look is pale: a little more contrast, unless the script chose its own
        if sc.view_settings.view_transform == "AgX" and sc.view_settings.look == "None":
            sc.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        pass
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = width, height, 100
    sc.render.threads_mode, sc.render.threads = "FIXED", job.get("threads", 3)
    sc.render.image_settings.file_format = "PNG"


_BLENDER_SAFE_IMPORTS = frozenset({"bpy", "bmesh", "math", "mathutils", "random", "colorsys", "itertools", "functools", "collections"})
_BLENDER_BAD_CALLS = frozenset({"open", "exec", "eval", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars", "breakpoint", "input"})


def _check_blender_ast(script: str) -> str | None:
    import ast
    tree = ast.parse(script, "scene.py")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top not in _BLENDER_SAFE_IMPORTS:
                    return f"disallowed import '{alias.name}' in Blender scene script"
        elif isinstance(node, ast.ImportFrom):
            top = (node.module or "").split(".")[0]
            if top not in _BLENDER_SAFE_IMPORTS:
                return f"disallowed import from '{node.module}' in Blender scene script"
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            return f"disallowed dunder attribute '{node.attr}' in Blender scene script"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _BLENDER_BAD_CALLS:
            return f"disallowed builtin call '{node.func.id}()' in Blender scene script"
    return None


def _safe_builtins():
    import builtins as _b
    keep = ("abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter", "float", "frozenset", "int",
            "isinstance", "len", "list", "map", "max", "min", "pow", "print", "range", "reversed", "round",
            "set", "slice", "sorted", "str", "sum", "tuple", "type", "zip", "Exception", "ValueError", "TypeError",
            "IndexError", "KeyError", "RuntimeError", "ZeroDivisionError", "True", "False", "None")
    out = {k: getattr(_b, k) for k in keep if hasattr(_b, k)}

    def _restricted_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.split(".")[0] not in _BLENDER_SAFE_IMPORTS:
            raise ImportError(f"import '{name}' is not allowed in Blender scene scripts")
        return __import__(name, globals, locals, fromlist, level)

    out["__import__"] = _restricted_import
    return out


def _run_script(script):
    """The script itself. Returns False (with the error in the report) when it breaks."""
    script = re.sub(r"^\s*```\w*\n|\n```\s*$", "", script)
    if "\n" not in script and "\\n" in script:
        script = script.replace("\\n", "\n")
    try:
        err = _check_blender_ast(script)
    except SyntaxError as e:
        report["error"] = f"line {e.lineno or 0}: SyntaxError: {e.msg}"
        return False
    if err:
        report["error"] = f"SecurityError: {err}"
        return False
    space = {f.__name__: f for f in (mat, box, ball, cylinder, ring, words, spin_shape, light, sky, extent, studio, camera, animate)}
    space.update(cube=box, sphere=ball, torus=ring, text=words, material=mat)         # what they're called elsewhere
    space.update(bpy=bpy, math=math, random=random, Vector=Vector, __name__="scene", __builtins__=_safe_builtins())
    random.seed(1)                                  # made again = the same scene
    try:
        exec(compile(script, "scene.py", "exec"), space)
    except SystemExit:
        pass
    except Exception as e:
        at = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == "scene.py"]
        src = script.splitlines()
        line = at[-1] if at else getattr(e, "lineno", 0) or 0
        said = " ".join(str(e).split())
        report["error"] = f"line {line}: {src[line - 1].strip()[:200] if 0 < line <= len(src) else ''}\n{type(e).__name__}: {said[:400]}{_hint(e)}"
        return False
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    now = len([o for o in _solids() if not o.get("studio")])
    if "studio" in early and early["studio"][1] != now:         # called too early: do it again, now that everything stands
        studio(early["studio"][0])
    if "camera" in early and (early["camera"][1] not in (now, now + 1) or early["camera"][2] != len(_moving())):
        camera(**early["camera"][0])
    return True


def _something_moves():
    """Keyframes, drivers or physics anywhere? A still scene has 250 frames too: they'd all be rendered, for hours, all the same."""
    sc = bpy.context.scene
    return bool(sc.get("kit_anim") or len(bpy.data.actions) or sc.rigidbody_world or any(
        o.animation_data and o.animation_data.drivers or any(m.type in ("CLOTH", "FLUID", "SOFT_BODY", "PARTICLE_SYSTEM", "OCEAN", "WAVE", "BUILD", "NODES",
                                                                       "DYNAMIC_PAINT") for m in o.modifiers) for o in sc.objects))


def main():
    sc = None
    if job.get("base"):
        bpy.ops.wm.open_mainfile(filepath=job["base"])
        before.update(o.name for o in bpy.context.scene.objects)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    setup(job.get("width", 640), job.get("height", 360), job.get("samples", 32))        # before the script, so nothing in it renders for hours
    if job.get("script") and not _run_script(job["script"]):
        return
    sc = bpy.context.scene
    solid = [o for o in sc.objects if o.type in SOLID]
    if not solid:
        report["error"] = "the scene is empty: nothing was built"
        return
    shines = any(n.type in ("BSDF_PRINCIPLED", "EMISSION")
                 and ((inp := n.inputs.get("Emission Strength") or n.inputs.get("Strength")) is not None and inp.default_value > 0)
                 for o in solid for m in o.data.materials if m and m.node_tree for n in m.node_tree.nodes)
    if not any(o.type == "LIGHT" for o in sc.objects) and not (shines or sc.world):
        studio()
        report["notes"].append("there was no light, so studio light and a floor were added")
    if not sc.world:
        sky(power=0.2)
    if not sc.camera:
        camera()
        report["notes"].append("there was no camera, so one was aimed at everything")
    bare = [o.name for o in solid if not any(o.data.materials)]
    if bare:
        report["notes"].append("no material on: " + ", ".join(bare[:8]))
    loose = _loose()
    if loose and job.get("blend"):
        report["notes"].append("touching nothing (floating?): " + ", ".join(loose[:8]))
    mid, r = extent()
    report.update(objects=[o.name for o in solid][:60], count=len([o for o in solid if not o.get("studio")]), size=round(r * 2, 3), frames=[sc.frame_start, sc.frame_end] if sc.get("kit_anim")
                  or any(o.animation_data for o in sc.objects) else [1, 1], version=bpy.app.version_string)
    if job.get("blend"):
        bpy.ops.wm.save_as_mainfile(filepath=job["blend"])
        report["files"].append(job["blend"])
    if job.get("export"):
        out = job["export"]
        for o in [o for o in sc.objects if o.get("studio")]:             # the thing itself, without the studio around it
            bpy.data.objects.remove(o)
        for m in bpy.data.materials:                                     # made-up patterns don't travel: the plain colour does
            for ln in [x for x in m.node_tree.links if x.to_node.type == "BSDF_PRINCIPLED" and x.from_node.type in ("MIX", "BUMP")] if m.node_tree else []:
                m.node_tree.links.remove(ln)
        if out.endswith(".glb"):
            bpy.ops.export_scene.gltf(filepath=out, export_apply=True)
        elif out.endswith(".stl"):
            bpy.ops.wm.stl_export(filepath=out)
        elif out.endswith(".obj"):
            bpy.ops.wm.obj_export(filepath=out)
        else:
            bpy.ops.wm.usd_export(filepath=out)
        report["files"].append(out)
    if job.get("frames_to") and not _something_moves():
        report["error"] = "nothing moves in this scene, so there's no video to make. Use animate() in the script"
        return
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
