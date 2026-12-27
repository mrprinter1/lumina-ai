"""Places for the jewel, all modelled here (no downloaded assets), and camera moves that work in every one of them.

    moon      a pale moon rising behind the ring over black water, rings of ripples
    silk      wine-red satin in a swirl of folds
    marble    polished green marble, light veins
    sun       warm plaster and drifting palm shadows
    obsidian  chiselled black stone veined with gold
    gala      evening lights out of focus

Moves, whole ring: wide (the place's own signature), turn, arc, descend, slide, wake (light comes up), focus
Moves, close-up:   close (the place's own signature), rise (from under the head up to the stone), band (along the shoulder)

A shot is called <world>-<move>, e.g. moon-wake, silk-rise. render.py picks them up like any other shot."""
import math

import bpy
import numpy as np
from mathutils import Euler, Vector

FAR, NEAR = ("wide", "turn", "arc", "descend", "slide", "wake", "focus"), ("close", "rise", "band")
MOVES = {**{m: 192 for m in FAR}, **{m: 168 for m in NEAR}}          # frames at 24 fps
WORLDS = ("moon", "silk", "marble", "sun", "obsidian", "gala")
SHOTS = {"%s-%s" % (w, m): n for w in WORLDS for m, n in MOVES.items()}
SPARKLE = {**{m: (70, 3.0) for m in FAR}, **{m: (34, 1.6) for m in NEAR}}                    # small lamps only the stones see: how many, how bright
BRIGHT = ("sun",)                                                    # lit all round instead of from the front
# how each place likes to be seen: camera height, how far above that a descent starts, lowest close-up, lens opening, metal
VIEW = {"moon": (7.5, 30, 3, 1.6, 0.85), "silk": (28, 26, 15, 2.0, 0.90), "marble": (13, 27, 4, 2.2, 0.90),
        "sun": (15, 22, 5, 1.8, 0.75), "obsidian": (17, 24, 5, 2.0, 0.92), "gala": (9, 26, 3, 1.6, 0.90)}
LIVE = {}                                                            # what moves inside a set


# ---------------------------------------------------------------- building blocks
def nodes(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes.clear()
    n, l = m.node_tree.nodes, m.node_tree.links
    return m, n, l, n.new("ShaderNodeOutputMaterial")


def principled(name, color, rough, spec=0.5, **more):
    m, n, l, out = nodes(name)
    b = n.new("ShaderNodeBsdfPrincipled")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Specular IOR Level"].default_value = spec
    for k, v in more.items():
        b.inputs[k.replace("_", " ")].default_value = v
    l.new(b.outputs[0], out.inputs[0])
    return m, n, l, b


def math_node(n, l, op, a, b=None):
    x = n.new("ShaderNodeMath")
    x.operation = op
    for i, v in enumerate((a, b)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            x.inputs[i].default_value = v
        else:
            l.new(v, x.inputs[i])
    return x.outputs[0]


def ramp(n, l, fac, stops):
    r = n.new("ShaderNodeValToRGB")
    e = r.color_ramp.elements
    while len(e) < len(stops):
        e.new(0.5)
    for el, (p, c) in zip(e, stops):
        el.position, el.color = p, (*c, 1) if len(c) == 3 else c
    l.new(fac, r.inputs[0])
    return r.outputs[0]


def veins(n, l, scale, width, seed, stretch=(1, 1, 1), warp=1.2):
    """Thin meandering lines: where a warped noise crosses its middle value. 1 on the line, 0 away from it."""
    c, mp, nz = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeMapping"), n.new("ShaderNodeTexNoise")
    mp.inputs["Location"].default_value = (seed, seed * 1.7, seed * 0.3)
    mp.inputs["Rotation"].default_value = (0.4, 0.3, 0.7)
    mp.inputs["Scale"].default_value = stretch
    l.new(c.outputs["Object"], mp.inputs[0])
    l.new(mp.outputs[0], nz.inputs["Vector"])
    nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value = scale, 6
    nz.inputs["Distortion"].default_value = warp
    d = math_node(n, l, "ABSOLUTE", math_node(n, l, "SUBTRACT", nz.outputs[0], 0.5))
    return math_node(n, l, "SUBTRACT", 1.0, math_node(n, l, "MINIMUM", math_node(n, l, "DIVIDE", d, width), 1.0)), mp


def mesh(name, verts, faces, mat, smooth=True):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, v)) for v in verts], [], [tuple(map(int, f)) for f in faces])
    me.materials.append(mat)
    me.polygons.foreach_set("use_smooth", [smooth] * len(me.polygons))
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def prim(op, mat, bevel=0.0, **k):
    getattr(bpy.ops.mesh, "primitive_%s_add" % op)(**k)
    o = bpy.context.object
    o.data.materials.append(mat)
    if bevel:
        b = o.modifiers.new("b", "BEVEL")
        b.width, b.segments, b.limit_method = bevel, 5, "ANGLE"
        o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
        o.data.set_sharp_from_angle(angle=math.radians(40))
    return o


def panel(loc, target, w, h, radiance, color=(1, 1, 1), seen=False):
    """Soft light for the set. The jewel has its own studio, so by default it does not reflect this one."""
    d = bpy.data.lights.new("panel", "AREA")
    d.shape, d.size, d.size_y = "RECTANGLE", w, h
    d.energy, d.color = radiance * math.pi * w * h, color
    o = bpy.data.objects.new("panel", d)
    bpy.context.scene.collection.objects.link(o)
    o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    o.visible_camera = False
    o.visible_glossy = o.visible_transmission = seen
    return o


def only_camera(o, glossy=False):
    o.visible_diffuse = o.visible_transmission = o.visible_shadow = o.visible_volume_scatter = False
    o.visible_glossy = glossy
    return o


def glow(name, loc, size, stops, glossy=False, strength=1.0):
    """A disc of light facing the camera, coloured from its centre outward; fades to nothing at the rim."""
    m, n, l, out = nodes(name)
    c, g = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeVectorMath")
    g.operation = "LENGTH"
    l.new(c.outputs["Object"], g.inputs[0])
    r = math_node(n, l, "MULTIPLY", g.outputs["Value"], 2.0)
    e, t, a = n.new("ShaderNodeEmission"), n.new("ShaderNodeBsdfTransparent"), n.new("ShaderNodeAddShader")
    l.new(ramp(n, l, r, stops), e.inputs[0])
    e.inputs[1].default_value = strength
    l.new(e.outputs[0], a.inputs[0])
    l.new(t.outputs[0], a.inputs[1])
    l.new(a.outputs[0], out.inputs[0])
    o = prim("plane", m, size=1, location=loc, rotation=(math.radians(90), 0, 0))
    o.scale = (size, size, 1)
    return only_camera(o, glossy)


# ---------------------------------------------------------------- the places
def moon():
    m, n, l, b = principled("water", (0.001, 0.002, 0.004), 0.015, 0.6)
    c, d = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeVectorMath")
    d.operation = "LENGTH"
    l.new(c.outputs["Object"], d.inputs[0])
    r = d.outputs["Value"]
    phase = n.new("ShaderNodeValue")
    ring = math_node(n, l, "SINE", math_node(n, l, "SUBTRACT", math_node(n, l, "MULTIPLY", r, 1.05), phase.outputs[0]))
    fade = math_node(n, l, "DIVIDE", 1.0, math_node(n, l, "ADD", 1.0, math_node(n, l, "MULTIPLY", r, 0.045)))
    ripple = math_node(n, l, "MULTIPLY", ring, fade)
    nz = n.new("ShaderNodeTexNoise")                                 # a breath of wind over the rings
    nz.noise_dimensions = "4D"
    nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value = 0.06, 2
    l.new(c.outputs["Object"], nz.inputs["Vector"])
    bump = n.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 1.0, 0.085
    l.new(math_node(n, l, "ADD", ripple, math_node(n, l, "MULTIPLY", nz.outputs[0], 7.0)), bump.inputs["Height"])
    l.new(bump.outputs[0], b.inputs["Normal"])
    prim("plane", m, size=3000)
    halo = glow("halo", (0, 520, 95), 1500, [(0, (0.016, 0.030, 0.062)), (0.35, (0.005, 0.011, 0.026)), (1, (0, 0, 0))], True)
    # the moon: a lit disc with faint seas
    mm, n, l, out = nodes("moon")
    c, g, nz, e = (n.new("ShaderNode" + k) for k in ("TexCoord", "VectorMath", "TexNoise", "Emission"))
    g.operation = "LENGTH"
    l.new(c.outputs["Object"], g.inputs[0])
    l.new(c.outputs["Object"], nz.inputs["Vector"])
    nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value = 3.2, 5
    l.new(ramp(n, l, nz.outputs[0], [(0.36, (0.20, 0.23, 0.30)), (0.60, (0.52, 0.57, 0.68))]), e.inputs[0])
    edge = ramp(n, l, math_node(n, l, "MULTIPLY", g.outputs["Value"], 2.0), [(0.0, (1, 1, 1)), (0.93, (0.62,) * 3), (1.0, (0, 0, 0))])
    l.new(edge, e.inputs[1])
    t, a = n.new("ShaderNodeBsdfTransparent"), n.new("ShaderNodeAddShader")
    l.new(e.outputs[0], a.inputs[0]); l.new(t.outputs[0], a.inputs[1]); l.new(a.outputs[0], out.inputs[0])
    disc = prim("circle", mm, radius=0.5, vertices=256, fill_type="NGON", location=(0, 500, 0), rotation=(math.radians(90), 0, 0))
    disc.scale = (170, 170, 1)
    LIVE.update(phase=phase.outputs[0], wind=nz, moon=only_camera(disc, True), halo=halo)
    return dict(ambient=(0, 0, 0), sink=1.6)


def silk():
    m, n, l, b = principled("silk", (0.085, 0.0015, 0.008), 0.40, 0.45, Sheen_Weight=0.12, Sheen_Roughness=0.35)
    b.inputs["Specular Tint"].default_value = (1.0, 0.45, 0.50, 1)
    b.inputs["Sheen Tint"].default_value = (1.0, 0.35, 0.42, 1)
    c, w = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeTexNoise")
    w.inputs["Scale"].default_value = 9.0
    l.new(c.outputs["Object"], w.inputs["Vector"])
    bump = n.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.05, 0.05
    l.new(w.outputs[0], bump.inputs["Height"])
    l.new(bump.outputs[0], b.inputs["Normal"])
    # cloth let fall on a table: long folds that wander, split and meet, and a quiet hollow where the ring stands
    g = np.concatenate([np.linspace(-260, -72, 110), np.linspace(-71, 71, 640), np.linspace(72, 260, 110)])
    x, y = np.meshgrid(g, g, indexing="ij")
    r = np.hypot(x, y)
    wave = lambda ax, ay, p: np.sin(ax * x + ay * y + p)
    across = 0.80 * x + 0.60 * y + 7.0 * wave(0.021, -0.034, 0.5) + 3.2 * wave(-0.052, 0.061, 2.0) + 1.3 * wave(0.12, 0.10, 4.0)
    other = -0.35 * x + 0.94 * y + 8.0 * wave(0.031, 0.022, 1.3) + 2.5 * wave(0.07, -0.05, 3.1)
    crest = lambda v, period, k: (0.5 + 0.5 * np.sin(2 * np.pi * v / period)) ** k
    big = crest(across, 27, 1.7) * (0.55 + 0.45 * wave(-0.018, 0.029, 0.7))
    mid = crest(across + 2.2 * wave(0.05, 0.02, 0), 12.5, 2.0) * (0.5 + 0.5 * wave(0.041, 0.017, 2.2))
    slant = crest(other, 34, 2.4) * (0.5 + 0.5 * wave(0.026, -0.013, 4.4))
    grow = np.clip((r - 6) / 30, 0, 1)
    grow = grow * grow * (3 - 2 * grow)
    h = grow * (9.0 * big + 3.2 * mid + 6.0 * slant) + (1 - grow) * 0.5 * mid + 0.02 * np.clip(r - 20, 0, 90)
    v = np.stack([x, y, h], -1).reshape(-1, 3)
    q = len(g)
    i, j = np.meshgrid(np.arange(q - 1), np.arange(q - 1), indexing="ij")
    f = np.stack([i * q + j, (i + 1) * q + j, (i + 1) * q + j + 1, i * q + j + 1], -1).reshape(-1, 4)
    LIVE["cloth"] = mesh("cloth", v, f, m)
    LIVE["key"] = panel((-95, 45, 46), (0, 0, 4), 46, 46, 15, (1, 0.90, 0.86), True)
    panel((80, -60, 60), (0, 0, 4), 20, 60, 2.0, (1, 0.85, 0.85))
    return dict(ambient=(0.02, 0.012, 0.014), sink=1.3)


def marble():
    m, n, l, b = principled("marble", (0.01, 0.06, 0.045), 0.07, 0.55)
    c, nz = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeTexNoise")
    l.new(c.outputs["Object"], nz.inputs["Vector"])
    nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value, nz.inputs["Distortion"].default_value = 0.045, 9, 1.6
    base = ramp(n, l, nz.outputs[0], [(0.32, (0.002, 0.016, 0.012)), (0.52, (0.008, 0.060, 0.043)), (0.72, (0.030, 0.135, 0.095))])
    big, _ = veins(n, l, 0.012, 0.011, 3.0, (0.7, 3.0, 2.4), 0.9)
    fine, _ = veins(n, l, 0.036, 0.010, 11.0, (0.7, 2.6, 2.0), 0.8)
    v = math_node(n, l, "MAXIMUM", math_node(n, l, "POWER", big, 1.6), math_node(n, l, "MULTIPLY", math_node(n, l, "POWER", fine, 2.0), 0.35))
    mix = n.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    l.new(v, mix.inputs["Factor"])
    l.new(base, mix.inputs[6])
    mix.inputs[7].default_value = (0.52, 0.60, 0.50, 1)
    l.new(mix.outputs[2], b.inputs["Base Color"])
    prim("cylinder", m, 0.9, radius=19, depth=9, location=(0, 0, -4.5), vertices=256)
    prim("cylinder", m, 0.9, radius=31, depth=9, location=(3, 3, -13.5), vertices=256)
    prim("cube", m, 0.01, size=1, location=(0, 60, -68), scale=(600, 500, 100))
    prim("cube", m, 1.2, size=1, location=(46, 74, 25), scale=(34, 34, 86))
    prim("cube", m, 1.2, size=1, location=(-50, 96, 2), scale=(46, 34, 40))
    prim("cube", m, 0.01, size=1, location=(0, 170, 80), scale=(700, 10, 400))
    LIVE["pass"] = prim("cylinder", m, 0.9, radius=9, depth=120, location=(-24, -52, -20), vertices=128)   # slides by, out of focus
    LIVE["pass"].visible_glossy = LIVE["pass"].visible_shadow = LIVE["pass"].visible_transmission = False
    panel((-90, 10, 95), (0, 20, 0), 40, 40, 14, (1, 0.96, 0.88))
    panel((60, 100, 110), (10, 100, 10), 60, 30, 8, (0.9, 1, 0.95))
    panel((40, -90, 50), (0, 0, 0), 30, 30, 5)
    return dict(ambient=(0.02, 0.026, 0.024), sink=0.03)


def frond(length, leaflets, width, bend):
    """Palm leaf, flat, growing along +X."""
    v, f = [], []
    spine = lambda s: np.array([length * s, bend * length * s * s])
    for side in (-1, 1):
        for i in range(leaflets):
            s = 0.10 + 0.9 * i / leaflets
            o = spine(s)
            ang = math.atan2(2 * bend * s, 1) + side * math.radians(62 - 34 * s)
            ln = length * 0.52 * math.sin(math.pi * min(1, 0.18 + 0.82 * s)) ** 0.8 + length * 0.05
            d, q = np.array([math.cos(ang), math.sin(ang)]), np.array([-math.sin(ang), math.cos(ang)])
            k = len(v)
            for a, w in ((0, 0.25), (0.25, 1), (0.6, 0.8), (1, 0.02)):
                p = o + d * ln * a - np.array([0, 0.10 * ln * a * a])
                v += [(*(p + q * width * w), 0), (*(p - q * width * w), 0)]
            f += [(k + 2 * j, k + 2 * j + 1, k + 2 * j + 3, k + 2 * j + 2) for j in range(3)]
    k = len(v)
    for j in range(13):
        p = spine(j / 12)
        v += [(p[0], p[1] + 0.5, 0), (p[0], p[1] - 0.5, 0)]
    f += [(k + 2 * j, k + 2 * j + 1, k + 2 * j + 3, k + 2 * j + 2) for j in range(12)]
    return v, f


def sun():
    m, n, l, b = principled("plaster", (0.52, 0.36, 0.24), 0.85, 0.2)
    c, nz = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeTexNoise")
    l.new(c.outputs["Object"], nz.inputs["Vector"])
    nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value = 0.16, 10
    l.new(ramp(n, l, nz.outputs[0], [(0.3, (0.43, 0.285, 0.185)), (0.7, (0.58, 0.41, 0.275))]), b.inputs["Base Color"])
    bump = n.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.35, 0.5
    l.new(nz.outputs[0], bump.inputs["Height"])
    l.new(bump.outputs[0], b.inputs["Normal"])
    prim("cylinder", m, 0.8, radius=17, depth=60, location=(0, 0, -30), vertices=200)
    prim("cube", m, 0.01, size=1, location=(0, 40, -65), scale=(900, 600, 100))
    prim("cube", m, 0.01, size=1, location=(0, 82, 60), scale=(900, 10, 500))
    # an arch standing against the wall
    pts = [(-24, -15)] + [(-24, 34)] + [(-24 * math.cos(q), 34 + 24 * math.sin(q)) for q in np.linspace(0.05, math.pi - 0.05, 60)] + [(24, 34), (24, -15)]
    v = [(x + 17, y, z) for y in (56, 78) for x, z in pts]
    k = len(pts)
    f = [tuple(range(k)), tuple(range(2 * k - 1, k - 1, -1))] + [(i, i + k, (i + 1) % k + k, (i + 1) % k) for i in range(k)]
    arch = mesh("arch", v, f, m, False)
    bv = arch.modifiers.new("b", "BEVEL"); bv.width, bv.segments, bv.limit_method = 0.8, 4, "ANGLE"
    d = bpy.data.lights.new("sun", "SUN")
    d.energy, d.angle, d.color = 5.2, math.radians(0.55), (1, 0.80, 0.58)
    s = bpy.data.objects.new("sun", d)
    bpy.context.scene.collection.objects.link(s)
    ray = Vector((0.80, 0.62, -0.62)).normalized()                   # from behind the camera's left shoulder, low
    s.rotation_euler = ray.to_track_quat("-Z", "Y").to_euler()
    s.visible_glossy = s.visible_transmission = False
    leaf = nodes("leaf")[0]
    n2, l2 = leaf.node_tree.nodes, leaf.node_tree.links
    l2.new(n2.new("ShaderNodeBsdfDiffuse").outputs[0], n2["Material Output"].inputs[0])
    LIVE["fronds"] = []
    right = ray.cross(Vector((0, 0, 1))).normalized()
    up = right.cross(ray).normalized()
    for (a, h, roll, ln, bend) in ((-52, 42, -26, 92, -0.28), (-44, -2, 14, 80, -0.20), (66, 48, 205, 80, 0.22)):
        o = mesh("frond", *frond(ln, 15, 2.6, bend), leaf, False)
        o.location = Vector((0, 40, 22)) - ray * 150 + right * a + up * h
        face = ray.to_track_quat("-Z", "Y").to_euler()
        o.rotation_euler = face
        o.visible_camera = o.visible_glossy = o.visible_transmission = o.visible_diffuse = False
        LIVE["fronds"].append((o, face, math.radians(roll), o.location.copy(), right))
    return dict(ambient=(0.30, 0.27, 0.27), sink=0.03)


def chisel(radius, seed, cuts, top=None, squash=1.0):
    """A rock as a mason would leave it: a ball cut by flat planes, with a little grain."""
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=7, radius=1)
    o = bpy.context.object
    co = np.empty(len(o.data.vertices) * 3)
    o.data.vertices.foreach_get("co", co)
    d = co.reshape(-1, 3)
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    rng = np.random.default_rng(seed)
    nrm = rng.normal(size=(cuts, 3))
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
    off = rng.uniform(0.72, 1.0, cuts)
    r = np.full(len(d), 1.12)
    for q, h in zip(nrm, off):
        c = d @ q
        r = np.where(c > 0.05, np.minimum(r, h / np.maximum(c, 0.05)), r)
    g = sum(a * np.sin(d @ (rng.normal(size=3) * k) + rng.uniform(0, 6)) for k, a in ((6, .012), (11, .008), (23, .005), (41, .003), (70, .002)))
    p = d * (r + g)[:, None] * radius
    p[:, 2] *= squash
    if top is not None:
        p[:, 2] = np.minimum(p[:, 2], top + 0.12 * np.sin(p[:, 0] * 0.9) * np.sin(p[:, 1] * 0.7))
    o.data.vertices.foreach_set("co", p.ravel())
    o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
    o.data.set_sharp_from_angle(angle=math.radians(24))
    return o


def obsidian():
    m, n, l, b = principled("obsidian", (0.012, 0.011, 0.011), 0.30, 0.5)
    v, _ = veins(n, l, 0.020, 0.013, 5.0, (1, 1.8, 2.4), 1.0)
    gold = math_node(n, l, "GREATER_THAN", v, 0.42)
    mix = n.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    l.new(gold, mix.inputs["Factor"])
    mix.inputs[6].default_value, mix.inputs[7].default_value = (0.012, 0.011, 0.011, 1), (1.0, 0.66, 0.28, 1)
    l.new(mix.outputs[2], b.inputs["Base Color"])
    l.new(gold, b.inputs["Metallic"])
    nz = n.new("ShaderNodeTexNoise")
    c = n.new("ShaderNodeTexCoord")
    l.new(c.outputs["Object"], nz.inputs["Vector"])
    nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value = 0.35, 12
    bump = n.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.55, 0.6
    l.new(nz.outputs[0], bump.inputs["Height"])
    l.new(bump.outputs[0], b.inputs["Normal"])
    for (rad, seed, cuts, top, sq, loc) in ((27, 2, 26, 11.0, 0.75, (0, 2, -11.0)), (30, 5, 22, None, 1.1, (-42, 46, -8)),
                                            (24, 9, 24, None, 1.2, (40, 40, -12)), (11, 7, 20, None, 0.9, (25, -9, -17)), (8, 12, 18, None, 0.9, (-25, -12, -19))):
        o = chisel(rad, seed, cuts, top, sq)
        o.location = loc
        o.data.materials.append(m)
    glow("ember", (10, 300, 30), 420, [(0, (0.085, 0.032, 0.010)), (0.45, (0.022, 0.008, 0.003)), (1, (0, 0, 0))])
    LIVE["key"] = panel((-85, 30, 75), (0, 0, 0), 36, 36, 26, (1, 0.90, 0.76), True)
    panel((70, 60, 50), (0, 10, -5), 14, 60, 18, (1, 0.72, 0.42), True)
    panel((30, -90, 45), (0, 0, -5), 30, 30, 4.5)
    return dict(ambient=(0.014, 0.012, 0.011), sink=0.25)


def gala():
    m, *_ = principled("floor", (0.003, 0.002, 0.002), 0.10, 0.6)
    prim("plane", m, size=3000)
    rng = np.random.default_rng(11)
    tones = ((1.0, 0.56, 0.20), (1.0, 0.70, 0.36), (1.0, 0.42, 0.14), (1.0, 0.86, 0.66), (0.95, 0.40, 0.30))
    mats = []
    for q, c in enumerate(tones):                                    # a lens out of focus: flat disc, slightly brighter rim
        for s in (0.10, 0.22, 0.45):
            mm, n, l, out = nodes("bokeh")
            co, g, e, t, a = (n.new("ShaderNode" + k) for k in ("TexCoord", "VectorMath", "Emission", "BsdfTransparent", "AddShader"))
            g.operation = "LENGTH"
            l.new(co.outputs["Object"], g.inputs[0])
            l.new(ramp(n, l, math_node(n, l, "MULTIPLY", g.outputs["Value"], 2.0),
                       [(0, [x * 0.62 for x in c]), (0.80, [x * 0.75 for x in c]), (0.90, c), (1.0, (0, 0, 0))]), e.inputs[0])
            e.inputs[1].default_value = s
            l.new(e.outputs[0], a.inputs[0]); l.new(t.outputs[0], a.inputs[1]); l.new(a.outputs[0], out.inputs[0])
            mats.append(mm)
    for i in range(130):
        y = rng.uniform(140, 620)
        x, z = rng.normal(0, 0.36) * y, abs(rng.normal(0.10, 0.17)) * y + 2
        o = prim("circle", mats[rng.integers(len(mats))], radius=0.5, vertices=64, fill_type="NGON", location=(x, y, z), rotation=(math.radians(90), 0, 0))
        q = rng.uniform(0.020, 0.062) * (y + 90)
        o.scale = (q, q, 1)
        only_camera(o, True)
    glow("warmth", (0, 700, 60), 1500, [(0, (0.075, 0.028, 0.010)), (0.5, (0.018, 0.006, 0.003)), (1, (0, 0, 0))], True)
    return dict(ambient=(0.01, 0.007, 0.005), sink=0.0)


def build(shot):
    LIVE.clear()
    scene = globals()[shot.split("-")[0]]()
    if shot.endswith("-wake"):
        LIVE["lamps"] = dimmers()
    return scene


def dimmers():
    """Everything in the set that gives light, as functions of 0..1."""
    out = []
    for d in bpy.data.lights:
        out.append(lambda x, d=d, e=d.energy: setattr(d, "energy", e * x))
    for m in bpy.data.materials:
        for e in [q for q in (m.node_tree.nodes if m.node_tree else []) if q.type == "EMISSION"]:
            plug = e.inputs["Strength"]
            if plug.is_linked:
                source = plug.links[0].from_socket
                k = m.node_tree.nodes.new("ShaderNodeMath")
                k.operation = "MULTIPLY"
                m.node_tree.links.new(source, k.inputs[0])
                m.node_tree.links.new(k.outputs[0], plug)
                plug, base = k.inputs[1], 1.0
            else:
                base = plug.default_value
            out.append(lambda x, plug=plug, base=base: setattr(plug, "default_value", base * x))
    return out


# ---------------------------------------------------------------- the moves
def aperture(cam, blur):
    """Real depth of field. `blur` is the lens opening in millimetres; Blender thinks our millimetres are metres."""
    cam.data.dof.aperture_fstop = cam.data.lens * 1e-3 / max(blur, 1e-4)


def pose(shot, t, root, cam, aim, light, twinkle, sink):
    world, move = shot.split("-")
    k, z = root["size"], root["base_z"] - sink
    m = max(0.75, min(1.6, root["stone_size"] / 5.8))
    mix = lambda a, b, x=t: a + (b - a) * x
    ease = lambda x: (lambda c: c * c * (3 - 2 * c))(max(0.0, min(1.0, x)))
    glide = 0.5 * t + 0.5 * ease(t)                                  # starts and ends gently, never stands still

    def turn(a, b):
        root.rotation_euler = Euler((0, 0, math.radians(mix(a, b))))
        root.location.z = z
        bpy.context.view_layer.update()
        return root.matrix_world @ Vector(root["focus"])

    def orbit(target, distance, elevation, side=0.0):
        e, a = math.radians(elevation), math.radians(side)
        return Vector(target) + distance * Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))

    def shoot(loc, look, lens, focus, blur):
        aim(cam, loc, look, lens, focus, 1)
        aperture(cam, blur)

    def alive(side=0.0, high=False):
        """Water, moon and leaves. The moon stays behind the ring when the camera goes round, only a little slower."""
        if world == "moon":
            LIVE["phase"].default_value = mix(0, 2 * math.pi * (4.5 if move in FAR else 3.5))
            next(i for i in LIVE["wind"].inputs if i.identifier == "W").default_value = mix(0, 0.5)
            x = -500 * math.tan(math.radians(side)) * 0.8
            LIVE["moon"].location = (x + (mix(-52, 6, glide) if move in FAR else mix(60, 20)), 500, mix(18, 96, glide) if move in FAR else 40)
            LIVE["halo"].location.x = LIVE["moon"].location.x
        elif world == "marble":
            LIVE["pass"].location.x = -200
        elif world == "sun":
            for i, (o, face, roll, home, right) in enumerate(LIVE["fronds"]):  # leaves in a light wind
                sway = math.radians(3.2) * math.sin(2 * math.pi * (0.75 * t + 0.27 * i))
                o.rotation_euler = (face.to_quaternion() @ Euler((0, 0, roll + sway)).to_quaternion()).to_euler()
                o.location = home + right * mix(-9, 9)

    twinkle(mix(-14, 14))
    close = move == "close"
    if move not in ("wide", "close"):
        height, above, low, blur, shine = VIEW[world]
        s = -1 if world == "sun" else 1                              # there the light comes from the other side
        if move in FAR:
            look, dist, lens = Vector((0, 0, 10.5 * k)), 116 * k, 62
            light(mix(-22, 14), shine, shine if world == "sun" else 1)
            if move == "turn":                                       # nothing moves but the ring
                f = turn(46 * s, 8 * s)
                alive()
                shoot(orbit(look, dist, height), look, lens, f, blur)
            elif move == "arc":                                      # nothing moves but the camera
                f, side = turn(26 * s, 26 * s), mix(-19, 17, glide)
                alive(side)
                shoot(orbit(look, dist, height, side), look, lens, f, blur)
            elif move == "descend":                                  # from above, down to the ring
                f = turn(34 * s, 20 * s)
                alive()
                shoot(orbit(look, dist, height + above * (1 - ease(t / 0.92)), mix(8, 0, glide)), look, lens, f, blur)
            elif move == "slide":                                    # a level dolly
                f, x = turn(24 * s, 34 * s), mix(17, -15, glide) * k
                look.x = x * 0.25
                alive()
                e = math.radians(height)
                shoot(Vector((x, -dist * math.cos(e), look.z + dist * math.sin(e))), look, lens, f, blur)
            elif move == "wake":                                     # the stone lights up first, then the place around it
                f = turn(32 * s, 20 * s)
                alive()
                light(mix(-60, 4, ease(t / 0.9)), shine * ease((t - 0.08) / 0.45), ease(t / 0.30) * (shine if world == "sun" else 1))
                LIVE["fill"].default_value = ease((t - 0.10) / 0.60)
                for lamp in LIVE["lamps"]:
                    lamp(ease((t - 0.10) / 0.60))
                shoot(orbit(look, dist, height), look, lens, f, blur)
            else:                                                    # focus: starts as soft light, becomes a ring
                f, pull = turn(38 * s, 24 * s), ease(t / 0.45)
                alive()
                shoot(orbit(look, dist, height), look, lens, f + Vector((0, -mix(40, 0, pull), 0)), mix(6.5, blur, pull))
        else:
            light(mix(-16, 14), min(1, shine + 0.05), 0.8 if world == "sun" else 1)
            if move == "rise":
                f = turn(30 * s, 50 * s)
                alive()
                look = f + Vector((0, 0, mix(-3.6, -0.8, glide) * m))
                shoot(orbit(look, mix(48, 43, glide) * m, mix(low, 48, glide)), look, 88, f + Vector((0, mix(-3.0, -1.2) * m, 0)), 1.6)
            else:                                                    # band: the shoulder first, then the head comes in
                f = turn(84 * s, 56 * s)
                alive()
                look = Vector((0, 0, mix(0.52, 0.86, glide) * f.z))
                shoot(orbit(look, 50 * m, max(low, 14)), look, 88, look + Vector((0, -mix(9.5, 4.0, glide) * k, 0)), 1.5)
        return
    if world == "moon":
        LIVE["phase"].default_value = mix(0, 2 * math.pi * (4.5 if not close else 3.5))
        next(i for i in LIVE["wind"].inputs if i.identifier == "W").default_value = mix(0, 0.5)
        if not close:                                                # still camera, low over the water; the moon does the moving
            f = turn(34, 14)
            light(mix(-22, 10), 0.85, 1)
            LIVE["moon"].location = (mix(-52, 6, glide), 500, mix(18, 96, glide))
            LIVE["halo"].location.x = LIVE["moon"].location.x
            look = Vector((0, 0, 11.5 * k))
            shoot(orbit(look, 118 * k, 7.5), look, 62, f, 1.6)
        else:
            f = turn(20, 44)
            light(mix(-16, 14), 0.9, 1)
            LIVE["moon"].location = (mix(60, 20), 500, 40)
            look = f + Vector((0, 0, -2.4 * m))
            shoot(orbit(look, 47 * m, mix(9, 14)), look, 88, f + Vector((0, -2.5, 0)), 1.5)
    elif world == "silk":
        if not close:                                                # a slow spiral down into the folds
            f = turn(30, 30)
            light(mix(-20, 16), 0.9, 1)
            look = Vector((0, 0, mix(7, 10, glide) * k))
            shoot(orbit(look, mix(124, 104, glide) * k, mix(52, 27, glide), mix(-34, 12, glide)), look, 62, f, 2.2)
        else:
            f = turn(48, 30)
            light(mix(-12, 16), 0.95, 1)
            look = f + Vector((0, 0, -2.6 * m))
            shoot(orbit(look, 46 * m, mix(38, 30), mix(12, -10)), look, 92, f + Vector((0, -2.5, 0.5)), 1.7)
    elif world == "marble":
        if not close:                                                # a level slide past a column in the foreground
            f = turn(40, 22)
            light(mix(-24, 14), 0.9, 1)
            x = mix(-20, 15, glide) * k
            look = Vector((x * 0.22, 0, 10 * k))
            LIVE["pass"].location.x = -19
            shoot(Vector((x, -112 * k, 27 * k)), look, 60, f, 2.6)
        else:
            LIVE["pass"].location.x = -200
            f = turn(66, 44)
            light(mix(-16, 14), 0.95, 1)
            look = f + Vector((0, 0, mix(-6.5, -2.2, glide) * m))
            shoot(orbit(look, 48 * m, mix(12, 24, glide)), look, 88, f + Vector((0, -2.5, 0)), 1.6)
    elif world == "sun":
        for i, (o, face, roll, home, right) in enumerate(LIVE["fronds"]):     # leaves in a light wind
            sway = math.radians(3.2) * math.sin(2 * math.pi * (0.75 * t + 0.27 * i))
            o.rotation_euler = (face.to_quaternion() @ Euler((0, 0, roll + sway)).to_quaternion()).to_euler()
            o.location = home + right * mix(-9, 9)
        if not close:                                                # the camera only breathes; the shade moves across
            f = turn(-34, -14)
            light(mix(-10, 12), 0.75, 0.75)
            look = Vector((1.5 * k, 0, 9.5 * k))
            shoot(orbit(look, mix(122, 114, glide) * k, 15, 6), look, 60, f, 1.8)
        else:
            f = turn(-46, -26)
            light(mix(-12, 12), 0.8, 0.8)
            look = f + Vector((0, 0, -3.0 * m))
            shoot(orbit(look, 47 * m, 21, mix(-10, 8)), look, 88, f + Vector((0, -2.5, 0)), 1.6)
    elif world == "obsidian":
        if not close:                                                # rising arc over the edge of the rock
            f = turn(28, 28)
            light(mix(-40, 8, glide), mix(0.45, 0.95, ease(t / 0.6)), 1)
            look = Vector((0, 0, mix(5.5, 9.0, glide) * k))
            shoot(orbit(look, 120 * k, mix(5, 25, glide), mix(24, -8, glide)), look, 60, f, 2.2)
        else:
            f = turn(28, 50)
            light(mix(-16, 14), 0.95, 1)
            look = f + Vector((0, 0, -2.8 * m))
            shoot(orbit(look, 47 * m, 26, mix(-9, 9)), look, 88, f + Vector((0, -2.5, 0)), 1.7)
    else:
        if not close:                                                # around the ring, the lights drifting behind it
            f = turn(38, 26)
            light(mix(-18, 14), 0.9, 1)
            look = Vector((0, 0, 11.5 * k))
            pull = ease(t / 0.35)                                    # opens out of focus and finds the stone
            shoot(orbit(look, 114 * k, mix(7, 11), mix(-15, 13, glide)), look, 62, Vector((0, -mix(34, 0, pull), 0)) + f, mix(5.5, 1.4, pull))
        else:
            f = turn(24, 44)
            light(mix(-16, 14), 0.95, 1)
            look = f + Vector((0, 0, -2.2 * m))
            shoot(orbit(look, 46 * m, mix(12, 20), mix(8, -8)), look, 90, f + Vector((0, -2.5, 0)), 1.5)
