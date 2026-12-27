#!/usr/bin/env python3
"""Render a jewellery film with Blender (pip install bpy). Input: the folder written by prepare_ring.py.

    python video/render.py work/ out/ --shot lying --frames 0        # one still
    python video/render.py work/ out/ --shot macro --frames 0-71     # frames of a shot
Shots: lying (turntable on black mirror), macro (close on the stone), upright (standing turntable), set (pale pedestal);
and for rings with detail: reveal (out of the dark), glide (along the band to the head), rise (from under the head up to
the stone), zoomin and zoomout (whole ring to stone and back), orbit (around the standing ring), finale (black mirror);
and the calm set, 2-5 degrees a second with a still camera: dawn, profile, crown, mirror;
and the shots of worlds.py, named <world>-<move>: moon-wide, silk-close ...
"""
import argparse
import json
import math
import os
import time

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

import worlds

SHOTS = {"lying": 144, "macro": 120, "set": 120, "upright": 120,   # frames at 24 fps
         "reveal": 114, "glide": 102, "zoomin": 132, "rise": 120, "zoomout": 132, "orbit": 120, "finale": 132,
         "dawn": 168, "profile": 192, "crown": 168, "mirror": 192, **worlds.SHOTS}
LYING = ("lying", "finale", "mirror")
STORY = ("reveal", "glide", "zoomin", "rise", "zoomout", "orbit", "finale", "dawn", "profile", "crown", "mirror", *worlds.SHOTS)   # shots in which the light travels too
WORLD = {}   # light controls of the scene, filled by build()
METALS = {"yellow": (1.0, 0.69, 0.31), "white": (0.86, 0.86, 0.87), "rose": (1.0, 0.62, 0.48)}
STONES = {"diamond": (1, 1, 1), "pink": (1.0, 0.50, 0.62), "sapphire": (0.16, 0.30, 0.95), "emerald": (0.15, 0.80, 0.42)}


SHARP = 28   # degrees; edges sharper than this stay crisp


def node_mat(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes.clear()
    return m, m.node_tree.nodes, m.node_tree.links


def metal(color, rough=0.09):
    m, n, l = node_mat("metal")
    out, b = n.new("ShaderNodeOutputMaterial"), n.new("ShaderNodeBsdfPrincipled")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value = 1
    b.inputs["Roughness"].default_value = rough
    l.new(b.outputs[0], out.inputs[0])
    return m


def gem(color, ior=2.417, spread=0.02):
    """Glass that splits light into three wavelengths where it enters the stone, so facets throw coloured fire.

    Splitting only at the entry matters: doing it at every facet makes most paths carry no light after two bounces,
    and the stone turns grey and noisy."""
    m, n, l = node_mat("gem")

    def glass(col, index):
        g = n.new("ShaderNodeBsdfGlass")
        g.inputs["Color"].default_value = (*col, 1)
        g.inputs["Roughness"].default_value = 0
        g.inputs["IOR"].default_value = index
        return g

    parts = [glass([color[i] if i == ch else 0 for i in range(3)], ior + d) for ch, d in ((0, -spread), (1, 0), (2, spread))]
    add1, add2 = n.new("ShaderNodeAddShader"), n.new("ShaderNodeAddShader")
    l.new(parts[0].outputs[0], add1.inputs[0])
    l.new(parts[1].outputs[0], add1.inputs[1])
    l.new(add1.outputs[0], add2.inputs[0])
    l.new(parts[2].outputs[0], add2.inputs[1])
    path, inside, mix = n.new("ShaderNodeLightPath"), n.new("ShaderNodeMath"), n.new("ShaderNodeMixShader")
    inside.operation = "GREATER_THAN"
    inside.inputs[1].default_value = 0.5
    l.new(path.outputs["Transmission Depth"], inside.inputs[0])
    l.new(inside.outputs[0], mix.inputs[0])
    l.new(add2.outputs[0], mix.inputs[1])
    l.new(glass([c ** 0.25 for c in color], ior).outputs[0], mix.inputs[2])
    l.new(mix.outputs[0], n.new("ShaderNodeOutputMaterial").inputs[0])
    return m


def clear_shadow(mat):
    """Lamps shine through the stone instead of casting the shadow of a pebble."""
    n, l = mat.node_tree.nodes, mat.node_tree.links
    out = next(x for x in n if x.type == "OUTPUT_MATERIAL")
    path, mix, see = n.new("ShaderNodeLightPath"), n.new("ShaderNodeMixShader"), n.new("ShaderNodeBsdfTransparent")
    see.inputs[0].default_value = (0.75, 0.75, 0.75, 1)
    l.new(path.outputs["Is Shadow Ray"], mix.inputs[0])
    l.new(out.inputs[0].links[0].from_socket, mix.inputs[1])
    l.new(see.outputs[0], mix.inputs[2])
    l.new(mix.outputs[0], out.inputs[0])


def surface(name, color, rough, spec=0.5):
    m, n, l = node_mat(name)
    out, b = n.new("ShaderNodeOutputMaterial"), n.new("ShaderNodeBsdfPrincipled")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Specular IOR Level"].default_value = spec
    l.new(b.outputs[0], out.inputs[0])
    return m


def card(name, loc, target, w, h, power, color=(1, 1, 1)):
    """A softbox: lights and shows in reflections, never seen by the camera directly."""
    m, n, l = node_mat(name)
    out, e = n.new("ShaderNodeOutputMaterial"), n.new("ShaderNodeEmission")
    e.inputs["Color"].default_value = (*color, 1)
    e.inputs["Strength"].default_value = power
    l.new(e.outputs[0], out.inputs[0])
    bpy.ops.mesh.primitive_plane_add(size=1)
    o = bpy.context.object
    o.name = name
    o.scale = (w, h, 1)
    o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("Z", "Y").to_euler()
    o.data.materials.append(m)
    o.visible_camera = False
    return o


def load(path, mat, smooth):
    bpy.ops.wm.ply_import(filepath=path)
    o = bpy.context.object
    o.data.materials.clear()
    o.data.materials.append(mat)
    for p in o.data.polygons:
        p.use_smooth = smooth
    if smooth:
        exact = os.path.join(os.path.dirname(path), "normals.npy")
        if os.path.exists(exact):                                   # the true surface, not the triangles
            n = np.load(exact)                                      # per vertex (Rhino) or per triangle corner (STL)
            if len(n) == len(o.data.vertices):
                o.data.normals_split_custom_set_from_vertices(n)
            else:
                o.data.normals_split_custom_set(n)
        else:
            o.data.set_sharp_from_angle(angle=math.radians(SHARP))  # keep the crisp edges of CAD models
    return o


def image(rgb, name):
    h, w, _ = rgb.shape
    px = np.ones((h, w, 4), np.float32)
    px[..., :3] = rgb
    img = bpy.data.images.new(name, w, h, float_buffer=True, is_data=True)
    img.pixels.foreach_set(px.ravel())
    img.update()
    return img


def studio(dark, for_stone, shade=False, sparkle=(20, 1.0), w=2048, h=1024):
    """Environment image. A diamond shows what surrounds it: a bright side with black flags for contrast and small
    hot lights for sparkle. For the black set the far, low side stays unlit, so the mirror floor reflects black."""
    az = (0.5 - (np.arange(w) + 0.5) / w) * 2 * np.pi                 # Blender's equirectangular convention
    el = ((np.arange(h) + 0.5) / h - 0.5) * np.pi                     # first row is the bottom
    az, el = np.meshgrid(az, el)
    x, y, z = np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)
    step = lambda v, a, b: (lambda t: t * t * (3 - 2 * t))(np.clip((v - a) / (b - a), 0, 1))
    front = step(-y, -0.25, 0.35)
    if shade:                                                        # stays put while the light travels: whatever the
        behind = 1 - step(np.abs(np.degrees(np.arctan2(x, y))), 26, 44)  # mirror floor would show the camera stays black
        return image(np.repeat((1 - behind * (1 - step(z, 0.80, 0.92)))[..., None], 3, 2), "shade")
    base = 0.62 * front + 0.8 * step(z, 0.6, 0.9) * (1 - front) if dark else 0.9 + 1.0 * step(z, 0.3, 0.9)
    deg = np.degrees(np.arctan2(x, -y))                              # 0 = camera side
    around = lambda c: np.abs((deg - c + 180) % 360 - 180)
    if not for_stone:
        # polished gold wants two broad soft boxes and a dark gap between them; many strips would read as grooves
        base = base * 0.45 * (1 - 0.8 * (1 - step(around(8), 10, 34)))
        for c, half, top in ((-66, 20, 3.0), (72, 15, 3.6), (150, 9, 2.6), (-148, 9, 2.6)):
            base += top * (1 - step(around(c), half, half + 14)) * step(z, 0.02, 0.2) * (1 - step(z, 0.72, 0.95))
    else:
        flags = np.zeros_like(x)
        for c, half in ((0, 9), (-50, 5), (47, 6), (-94, 8), (92, 8), (150, 14), (-150, 14)):
            d = around(c)
            flags = np.maximum(flags, 1 - step(d, half, half + 4))
        base = base * (1 - 0.94 * flags * (z < 0.86))
        for c, half, top in ((-74, 9, 5.0), (70, 8, 5.5), (-28, 6, 3.2), (28, 5, 2.6), (124, 4, 4.5), (-124, 4, 4.5)):
            d = around(c)                      # tall strip boxes
            base += top * (1 - step(d, half, half + 2)) * step(z, 0.05, 0.12) * (1 - step(z, 0.8, 0.86))
        rng = np.random.default_rng(4)
        for _ in range(sparkle[0]):
            # sparkle: few, tiny, very bright and soft-edged, so a facet flashes up and fades over a few frames
            a, e = np.radians(rng.uniform(-125, 125)), np.radians(rng.uniform(8, 82))
            v = np.array([np.cos(e) * np.sin(a), -np.cos(e) * np.cos(a), np.sin(e)])
            off = np.degrees(np.arccos(np.clip(x * v[0] + y * v[1] + z * v[2], -1, 1)))
            base += sparkle[1] * rng.uniform(250, 900) * np.exp(-(off / rng.uniform(0.55, 0.95)) ** 2)
    tint = (1, 1, 1) if dark else (0.93, 0.97, 1.03) if for_stone else (1, 1, 1)
    return image(base[..., None] * np.array(tint), "stone" if for_stone else "metal")


def build(work, shot, metal_name, stone_name, w, h, samples):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.world = bpy.data.worlds.new("w")
    sc.world.use_nodes = True
    nt = sc.world.node_tree
    bg = nt.nodes["Background"]
    tex = nt.nodes.new("ShaderNodeTexEnvironment")
    place = shot in worlds.SHOTS
    dark = shot != "set" and shot.split("-")[0] not in worlds.BRIGHT
    tex.image = studio(dark, False)
    shade, times = nt.nodes.new("ShaderNodeTexEnvironment"), nt.nodes.new("ShaderNodeVectorMath")
    shade.image, times.operation = studio(True, False, shade=True), "MULTIPLY"
    nt.links.new(tex.outputs[0], times.inputs[0])
    nt.links.new((shade if shot in STORY else tex).outputs[0], times.inputs[1] if shot in STORY else bg.inputs[0])
    if shot in STORY:
        nt.links.new(times.outputs[0], bg.inputs[0])
    coord, sweep = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeMapping")   # lets the light travel
    nt.links.new(coord.outputs["Generated"], sweep.inputs[0])
    nt.links.new(sweep.outputs[0], tex.inputs[0])
    # Two studios at once. The stone's facets are perfectly sharp ("singular" rays) and see flags, strips and tiny
    # sparkle lights; the slightly brushed metal sees broad soft boxes only.
    tex2, bg2, both = (nt.nodes.new(k) for k in ("ShaderNodeTexEnvironment", "ShaderNodeBackground", "ShaderNodeMixShader"))
    # the smaller the stones in the frame, the more lamps they need to meet one now and then
    tex2.image = studio(dark, True, sparkle=(worlds.sparkle(shot) if place else (20, 1.0)))
    nt.links.new(tex2.outputs[0], bg2.inputs[0])
    twinkle = nt.nodes.new("ShaderNodeMapping")
    nt.links.new(coord.outputs["Generated"], twinkle.inputs[0])
    nt.links.new(twinkle.outputs[0], tex2.inputs[0])
    WORLD.update(twinkle=twinkle, sweep=sweep, metal=bg, stone=bg2)
    black, mix, path = (nt.nodes.new(k) for k in ("ShaderNodeBackground", "ShaderNodeMixShader", "ShaderNodeLightPath"))
    black.inputs[0].default_value = (0, 0, 0, 1)                    # the camera itself never sees the studio
    nt.links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
    nt.links.new(path.outputs["Is Singular Ray"], both.inputs[0])
    nt.links.new(bg.outputs[0], both.inputs[1])
    nt.links.new(bg2.outputs[0], both.inputs[2])
    if place:                                                        # the set itself gets a flat, quiet fill
        fill, soft = nt.nodes.new("ShaderNodeBackground"), nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(path.outputs["Is Diffuse Ray"], soft.inputs[0])
        nt.links.new(both.outputs[0], soft.inputs[1])
        nt.links.new(fill.outputs[0], soft.inputs[2])
        both = soft
    nt.links.new(both.outputs[0], mix.inputs[1])
    nt.links.new(black.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], nt.nodes["World Output"].inputs[0])

    root = bpy.data.objects.new("jewel", None)
    sc.collection.objects.link(root)
    ring = load(os.path.join(work, "ring.ply"), metal(METALS[metal_name]), True)
    has_stone = os.path.exists(os.path.join(work, "stone.ply"))
    stone = load(os.path.join(work, "stone.ply"), gem(STONES[stone_name]), False) if has_stone else ring
    parts = (ring, stone) if has_stone else (ring,)
    for o in parts:
        o.parent = root
    # source: finger axis Z, head +Y
    co = np.empty(len(ring.data.vertices) * 3)
    ring.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    under = co[(np.abs(co[:, 0]) < 0.4) & (co[:, 1] < 0)]
    hole = float(under[:, 1].max()) + json.load(open(os.path.join(work, "info.json")))["inner_mm"] / 2
    stand = Matrix.Rotation(math.radians(90), 4, "X")               # head up, finger axis along Y
    lie = Matrix.Rotation(math.radians(180), 4, "Z")                # head toward the camera (-Y)
    pose = lie if shot in LYING else stand
    for o in parts:
        o.matrix_local = pose @ o.matrix_local
    bpy.context.view_layer.update()
    if shot in LYING:
        root.rotation_euler.x = math.radians(-5)
        bpy.context.view_layer.update()
    low = min((ring.matrix_world @ v.co).z for v in ring.data.vertices)
    root.location.z = -low
    root["base_z"] = -low
    info = json.load(open(os.path.join(work, "info.json")))
    lo, hi = info.get("main_stone_bounds") or info["ring_bounds"]
    focus = Vector([(p + q) / 2 for p, q in zip(lo, hi)])
    if not has_stone:
        focus.y = hi[1]
    root["focus"] = pose @ focus
    root["stone_size"] = max(hi[0] - lo[0], hi[2] - lo[2]) if has_stone else 6.0
    (x0, y0, _), (x1, y1, _) = info["ring_bounds"]
    root["hole"], root["band"] = hole, hole - y0                    # centre of the finger hole, and the band's outer radius
    root["inner"] = info["inner_mm"] / 2
    root["size"] = max(x1 - x0, y1 - y0) / 23.6                      # 1.0 = the ring the shots were framed on

    if place:
        scene = worlds.build(shot)
        fill.inputs[0].default_value = (*scene["ambient"], 1)
        worlds.LIVE["fill"] = fill.inputs[1]
        root["sink"] = scene["sink"]
        clear_shadow(stone.data.materials[0])
    elif shot != "set":
        bpy.ops.mesh.primitive_plane_add(size=2000)
        bpy.context.object.data.materials.append(surface("floor", (0.002, 0.002, 0.002), 0.06, 0.55))
    else:
        bg.inputs[1].default_value = 0.6
        bg2.inputs[1].default_value = 0.5
        # polished metal shows its surroundings: yellow and rose gold turn green on blue, so they get a warm set
        clay = surface("clay", (0.17, 0.24, 0.31) if metal_name == "white" else (0.36, 0.25, 0.18), 0.7, 0.25)
        def prim(op, mat=clay, bevel=1.2, **k):
            op(**k)
            o = bpy.context.object
            o.data.materials.append(mat)
            b = o.modifiers.new("b", "BEVEL"); b.width = bevel; b.segments = 6
            for p in o.data.polygons:
                p.use_smooth = True
            return o
        bpy.ops.mesh.primitive_plane_add(size=600, location=(0, 0, -60)); bpy.context.object.data.materials.append(clay)
        bpy.ops.mesh.primitive_plane_add(size=600, location=(0, 95, 0), rotation=(math.radians(90), 0, 0)); bpy.context.object.data.materials.append(clay)
        prim(bpy.ops.mesh.primitive_cylinder_add, radius=13, depth=60, location=(0, 0, -30), vertices=128)
        prim(bpy.ops.mesh.primitive_torus_add, bevel=0.01, major_radius=34, minor_radius=7, major_segments=128, minor_segments=48,
             location=(20, 52, 22), rotation=(math.radians(90), 0, math.radians(18)))
        prim(bpy.ops.mesh.primitive_uv_sphere_add, bevel=0.01, radius=13, segments=96, ring_count=48, location=(-30, 44, -4))
        t = (0, 0, 10)
        card("key", (-48, -30, 62), t, 26, 26, 17, (1, 0.96, 0.90))
        card("rim", (52, 26, 42), t, 10, 50, 9)
        card("front", (20, -72, 34), t, 12, 34, 4)

    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.dof.use_dof = True

    sc.render.engine = "CYCLES"
    c = sc.cycles
    c.device = "CPU"
    c.samples = samples
    c.use_adaptive_sampling = True
    c.adaptive_threshold = 0.03
    c.use_denoising = True
    c.max_bounces, c.transmission_bounces, c.glossy_bounces, c.diffuse_bounces = 24, 24, 6, 2
    c.caustics_reflective = False
    c.caustics_refractive = not place                             # lamps seen through the stone would only be noise
    c.sample_clamp_indirect = 400                                 # keep the flashes; finish.py turns them into glare
    sc.render.resolution_x, sc.render.resolution_y = w, h
    sc.render.use_persistent_data = True
    im = sc.render.image_settings                                   # true light values: see finish.py
    im.file_format, im.color_mode, im.color_depth, im.exr_codec = "OPEN_EXR", "RGB", "16", "ZIP"
    return sc, root, stone, cam


def use_gpu(sc):
    """Metal on a Mac, OptiX/CUDA/HIP elsewhere. Falls back to the CPU."""
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("METAL", "OPTIX", "CUDA", "HIP"):
        try:
            prefs.compute_device_type = kind
        except TypeError:
            continue
        prefs.get_devices()
        found = [d for d in prefs.devices if d.type == kind]
        if found:
            for d in prefs.devices:
                d.use = d.type == kind
            sc.cycles.device = "GPU"
            return kind
    return "CPU"


def aim(cam, loc, target, lens, focus, fstop):
    cam.location = loc
    cam.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = lens
    cam.data.clip_end = 5000
    cam.data.dof.focus_distance = (Vector(focus) - Vector(loc)).length
    cam.data.dof.aperture_fstop = fstop


def pose(shot, t, root, stone, cam):
    """t in 0..1 along the shot."""
    z = root["base_z"]
    k = root["size"]
    m = max(0.75, min(1.6, root["stone_size"] / 5.8))                # macro distance follows the main stone
    centre = lambda: root.matrix_world @ Vector(root["focus"])
    far = lambda p: Vector(p) * k
    # Slow, constant turns (4-14 degrees a second). Easing would make the middle of the turn feel rushed.
    turn = lambda a, b: math.radians(a + (b - a) * t)
    mix = lambda a, b, x: a + (b - a) * x
    soft = lambda x: (lambda c: c * c * (3 - 2 * c))(max(0.0, min(1.0, x)))

    def orbit(target, distance, elevation, side=0.0):
        e, a = math.radians(elevation), math.radians(side)
        return target + distance * Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))

    def light(sweep, metal=1.0, stone=1.0):
        WORLD["sweep"].inputs["Rotation"].default_value[2] = math.radians(sweep)
        WORLD["metal"].inputs[1].default_value = metal
        WORLD["stone"].inputs[1].default_value = stone

    if shot in worlds.SHOTS:
        def twinkle(deg):
            WORLD["twinkle"].inputs["Rotation"].default_value[2] = math.radians(deg)
        worlds.pose(shot, t, root, cam, aim, light, twinkle, root["sink"])
        return
    if shot in ("dawn", "profile", "crown", "mirror"):               # a slow ring would sparkle little: let its lights drift
        WORLD["twinkle"].inputs["Rotation"].default_value[2] = turn(-14, 14)
    if shot == "reveal":
        # out of the dark: the ring barely moves, the light finds it - first the stone, then the metal
        root.rotation_euler = Euler((0, 0, turn(38, 24)))
        light(mix(-70, 0, soft(t / 0.8)), soft((t - 0.10) / 0.55), soft(t / 0.42))
        look = far((0, 0, mix(17.5, 13.5, soft(t))))
        aim(cam, orbit(look, mix(78, 96, soft(t)) * k, mix(20, 26, t)), look, 90, root.matrix_world @ Vector(root["focus"]), 700)
    elif shot == "glide":
        # the ring rolls like a wheel under a still, close camera: branch, small stones, and the head arriving at the end
        # held high above the floor and turned about the centre of the finger hole
        root.rotation_euler = Euler((0, turn(-94, -23), 0))
        axle = Vector((0, 0, 60))
        root.location = axle - root.rotation_euler.to_matrix() @ Vector((0, 0, root["hole"]))
        light(mix(-18, 22, t))
        f = axle + Vector((0, 0, root["band"]))
        late = soft((t - 0.35) / 0.65)
        look = f + Vector((mix(0, -3.0, late), 0, mix(-0.8, 3.4, late)))
        aim(cam, orbit(look, mix(31, 40, late), 34, mix(-14, 10, t)), look, 100, f + Vector((0, 0, mix(0, 1.5, late))), 170)
    elif shot == "dawn":
        # the calm set: the camera stays put, the ring turns almost imperceptibly, and the light does the moving
        root.rotation_euler = Euler((0, 0, turn(32, 16)))
        light(mix(-60, 4, soft(t / 0.9)), soft((t - 0.08) / 0.45), soft(t / 0.32))
        look = far((0, 0, 12.0))
        aim(cam, orbit(look, 94 * k, 22), look, 86, root.matrix_world @ Vector(root["focus"]), 700)
    elif shot == "profile":
        root.rotation_euler = Euler((0, 0, turn(86, 52)))
        light(mix(-20, 14, t))
        look = far((0, 0, 12.0))
        aim(cam, orbit(look, 94 * k, 17), look, 86, root.matrix_world @ Vector(root["focus"]), 800)
    elif shot == "crown":
        root.rotation_euler = Euler((0, 0, turn(36, 52)))
        light(mix(-16, 14, t))
        bpy.context.view_layer.update()
        f = centre()
        look = f + Vector((0, 0, -1.7 * m))
        aim(cam, orbit(look, 41 * m, mix(23, 31, t)), look, 100, f + Vector((0, -1.8 * m, 0.2 * m)), 260)
    elif shot == "mirror":
        root.rotation_euler = Euler((math.radians(-5), 0, turn(-24, 6)))
        root.location.z = z
        light(mix(18, -8, t))
        look = far((0, 0, 0.8))
        aim(cam, orbit(look, 94 * k, 16), look, 82, far((0, -9, 3)), 900)
    elif shot in ("zoomin", "zoomout"):
        # whole ring <-> centre stone; the distance changes by equal ratios, so the speed feels constant all the way
        into = shot == "zoomin"
        x = soft(t) if into else 1 - soft(t)
        x = 0.5 * x + 0.5 * (t if into else 1 - t)                  # softened, but never standing still
        root.rotation_euler = Euler((0, 0, turn(34, 6) if into else turn(-8, -40)))
        light(mix(-24, 14, t) if into else mix(18, -10, t))
        bpy.context.view_layer.update()
        f = centre()
        whole, close = far((0, 0, 12.0)), f + Vector((0, 0, -0.5 * m))
        look = whole.lerp(close, x ** 0.7)
        away, near = 104 * k, (34 if into else 30) * m
        dist = away * (near / away) ** x
        aim(cam, orbit(look, dist, mix(17, 40, x) if into else mix(20, 60, x)), look, mix(86, 100, x),
            f + Vector((0, -1.5 * m, 0.6 * m)), mix(700, 220, x))
    elif shot == "orbit":
        # around the standing ring: branch, leaves and small stones in profile, the whole ring always in frame
        root.rotation_euler = Euler((0, 0, turn(96, 48)))
        light(mix(-30, 20, t))
        look = far((0, 0, 12.0))
        aim(cam, orbit(look, mix(104, 96, t) * k, mix(10, 24, t)), look, 86, root.matrix_world @ Vector(root["focus"]), 800)
    elif shot == "rise":
        # from under the head, past the petals, up to the face of the centre stone
        root.rotation_euler = Euler((0, 0, turn(36, 60)))
        light(mix(-20, 16, t))
        bpy.context.view_layer.update()
        f = centre()
        look = f + Vector((0, 0, mix(-3.2, -0.6, soft(t)))) * m
        aim(cam, orbit(look, mix(40, 36, t) * m, mix(-4, 52, soft(t))), look, 100, f + Vector((0, -2.2 * m * (1 - 0.6 * t), mix(-2.0, 0.8, soft(t)))), 200)
    elif shot == "finale":
        root.rotation_euler = Euler((math.radians(-5), 0, turn(-34, -2)))
        root.location.z = z
        light(mix(30, 0, soft(t)))
        look = far((0, mix(-6, 0, soft(t)), mix(2.2, 0.6, soft(t))))
        aim(cam, orbit(look, mix(72, 92, soft(t)) * k, mix(20, 14, t)), look, 82, far((0, -9, 3)), mix(300, 900, t))
    elif shot == "lying":
        root.rotation_euler = Euler((math.radians(-5), 0, turn(-34, 30)))
        root.location.z = z
        aim(cam, far((0, -92, 21)), far((0, 0, 1.0)), 82, far((0, -9, 3)), 900)
    elif shot == "macro":
        root.rotation_euler = Euler((0, 0, turn(24, 44)))
        bpy.context.view_layer.update()
        f = centre()
        aim(cam, f + Vector((3, -40 + 3 * t, 25 + 2 * t)) * m, f + Vector((0, 0, -1.6 * m)), 118, f + Vector((0, -1.5, 1)), 150)
    elif shot == "upright":
        root.rotation_euler = Euler((0, 0, turn(42, -4)))         # ends facing the camera, where the stone is brightest
        aim(cam, far((0, -88, 50)), far((0, 0, 11.5)), 78, far((0, 0, 16)), 900)
    else:
        root.rotation_euler = Euler((0, 0, turn(-26, 14)))
        aim(cam, far((3 - 4 * t, -94 + 6 * t, 38)), far((0, 0, 9.5)), 78, far((0, -2, 18)), 70)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work"); ap.add_argument("out")
    ap.add_argument("--shot", choices=SHOTS, required=True)
    ap.add_argument("--frames", default="0", help="N or A-B")
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--metal", choices=METALS, default="yellow")
    ap.add_argument("--stone", choices=STONES, default="diamond")
    ap.add_argument("--size", default="1080x1920")
    ap.add_argument("--samples", type=int, default=40)
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--bounces", type=int, default=12)
    ap.add_argument("--noise", type=float, default=0.05, help="adaptive sampling threshold; higher is faster")
    ap.add_argument("--gpu", action="store_true")
    a = ap.parse_args()
    w, h = map(int, a.size.split("x"))
    sc, root, stone, cam = build(a.work, a.shot, a.metal, a.stone, w, h, a.samples)
    sc.cycles.adaptive_threshold = a.noise
    sc.cycles.max_bounces = sc.cycles.transmission_bounces = a.bounces
    if a.gpu:
        print("device:", use_gpu(sc))
    if a.threads:
        sc.render.threads_mode, sc.render.threads = "FIXED", a.threads
    lo, _, hi = a.frames.partition("-")
    os.makedirs(a.out, exist_ok=True)
    for f in range(int(lo), int(hi or lo) + 1, a.step):
        path = os.path.abspath(os.path.join(a.out, "%s_%04d.exr" % (a.shot, f)))
        if os.path.exists(path):
            continue                                                # resume after an interruption
        pose(a.shot, f / (SHOTS[a.shot] - 1), root, stone, cam)
        sc.frame_set(f + 1)
        sc.render.filepath = path
        start = time.time()
        bpy.ops.render.render(write_still=True)
        print("frame %s %d %.1fs" % (a.shot, f, time.time() - start), flush=True)


if __name__ == "__main__":
    main()
