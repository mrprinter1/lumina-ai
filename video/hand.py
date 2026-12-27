"""A woman's hand that wears or holds the jewel: posing, fitting the finger to the ring, nails and skin.

The shape is Blender Studio's sculpture (CC0), cut out by prepare_hand.py; everything else is made here.
Frame used for posing: x towards the thumb side, y from wrist to fingertips, z out of the back of the hand; mm."""
import math
import os

import bpy
import numpy as np

NAMES = ("thumb", "index", "middle", "ring", "little")
# distance along the skin from the fingertip to the last joint, the middle joint and the knuckle
JOINTS = {"thumb": (28, 60, 100), "index": (24, 46, 92), "middle": (26, 53, 100), "ring": (25, 49, 95), "little": (20, 39, 78)}
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "hand.npz")
unit = lambda a: np.asarray(a, float) / np.linalg.norm(a)


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def turn(a, b):
    """The smallest rotation that takes direction a to direction b."""
    a, b = unit(a), unit(b)
    c, k = a @ b, np.cross(a, b)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


class Hand:
    def __init__(self):
        d = np.load(FILE)
        v, self.q, self.walk = d["v"].astype(float), d["q"], d["walk"]
        ring_at = lambda i, s: v[np.abs(self.walk[i] - s) < 1.6].mean(0)
        joints = {}
        for i, name in enumerate(NAMES):
            tip, a, b, c = ring_at(i, 3), *(ring_at(i, s) for s in JOINTS[name][:2]), JOINTS[name][2]
            far = ring_at(i, JOINTS[name][1] + (8 if name in ("thumb", "little") else 16))   # still on the free finger
            joints[name] = [b + unit(far - b) * (c - JOINTS[name][1]) * 0.96, b, a, tip]    # knuckle, middle, last, tip
        along = unit(joints["middle"][0] - v[self.walk[2] > self.walk[2].max() - 60].mean(0))
        across = joints["index"][0] - joints["little"][0]
        across = unit(across - (across @ along) * along)
        self.frame = np.array([across, along, np.cross(across, along)])       # left hand: this is the back of the hand
        self.origin = joints["middle"][0]
        self.v = (v - self.origin) @ self.frame.T
        self.joints = {k: [(p - self.origin) @ self.frame.T for p in j] for k, j in joints.items()}
        n = self.normals(self.v)
        self.back = n[:, 2]                                                     # +1 on the back of the hand, -1 on the palm
        self.rest, self.rest_joints = self.v.copy(), dict(self.joints)
        self.nailside = []                                                      # per finger: +1 where its nail looks
        for i, name in enumerate(NAMES):
            a = unit(self.joints[name][3] - self.joints[name][2])
            up = np.array([0.0, 0, 1])
            if name == "thumb":                                                 # turned towards the fingers: its nail faces out
                up = self.thumb_up(v, n, i)
            up = unit(up - (up @ a) * a)
            self.nailside.append(n @ up)
        self.lines = np.zeros(len(v))

    def normals(self, v):
        a, b = v[self.q[:, 2]] - v[self.q[:, 0]], v[self.q[:, 3]] - v[self.q[:, 1]]
        f = np.cross(a, b)
        n = np.zeros_like(v)
        for k in range(4):
            np.add.at(n, self.q[:, k], f)
        return n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]

    def thumb_up(self, v, n, i):
        """The nail side of the thumb is its flattest side: where the surface curves least around the last bone."""
        k = (self.walk[i] > 5) & (self.walk[i] < 13)
        a = unit(self.joints["thumb"][3] - self.joints["thumb"][2])
        p = self.v[k] - self.v[k].mean(0)
        p = p - (p @ a)[:, None] * a
        thin = np.linalg.eigh(p.T @ p)[1][:, 1]                                 # 0 is along the bone, 1 the thin way through
        return thin if thin[2] > 0 else -thin

    def angles(self):
        out = {}
        for k, j in self.joints.items():
            out[k] = [(round(math.degrees(math.atan2(d[0], d[1]))), round(math.degrees(math.atan2(-d[2], math.hypot(d[0], d[1])))))
                      for d in (unit(j[1] - j[0]), unit(j[2] - j[1]), unit(j[3] - j[2]))]
        return out

    def weights(self):
        """For every finger and bone (proximal, middle, last), how much each vertex follows it."""
        # which finger a point near the knuckles belongs to
        near = np.exp(-(self.walk - self.walk.min(0)) / 5.0)
        near /= near.sum(0)
        w = {}
        for i, name in enumerate(NAMES):
            last, mid, knuckle = JOINTS[name]
            d = self.walk[i]
            free = near[i] * (1 - smooth(d, knuckle - 20, knuckle + 14))
            tip, half = 1 - smooth(d, last - 5, last + 5), 1 - smooth(d, mid - 6, mid + 6)
            w[name] = (free * (1 - half), free * half * (1 - tip), free * tip)
        return w

    def pose(self, plan):
        """plan: finger -> (sideways, bend of the three bones), degrees; bends are measured from the plane of the palm."""
        out, rest = np.zeros_like(self.v), np.ones(len(self.v))
        w = self.weights()
        moved = {}
        for name, bones in w.items():
            j = self.joints[name]
            pos = [j[0]]
            for k in range(3):
                old = j[k + 1] - j[k]
                R = np.eye(3)
                if name in plan:
                    side, bend = math.radians(plan[name][0]), math.radians(plan[name][k + 1])
                    R = turn(old, [math.sin(side) * math.cos(bend), math.cos(side) * math.cos(bend), -math.sin(bend)])
                pos.append(pos[k] + R @ old)
                out += bones[k][:, None] * ((self.v - j[k]) @ R.T + pos[k])
                rest -= bones[k]
            moved[name] = pos
        self.v, self.joints = out + rest[:, None] * self.v, moved
        return self

    def section(self, finger, s, half=1.2):
        """Centre, direction and mean radius of a finger s mm from its tip."""
        i = NAMES.index(finger)
        c = lambda a: self.v[np.abs(self.walk[i] - a) < half].mean(0)
        axis = unit(c(s - 5) - c(s + 5))
        p = self.v[np.abs(self.walk[i] - s) < half] - c(s)
        p = p - (p @ axis)[:, None] * axis
        return c(s), axis, np.linalg.norm(p, axis=1)


    def fit(self, finger, s, radius, half):
        """Press the finger into a ring of this inner radius: round and snug under the band, a little fuller beside it."""
        c, a, _ = self.section(finger, s)
        i = NAMES.index(finger)
        d = self.v - c
        y = d @ a
        on = (self.walk[i] < JOINTS[finger][2] - 14) & (self.walk[i] <= self.walk.min(0) + 1e-6) & (np.abs(y) < 16)
        r = d - y[:, None] * a
        n = np.linalg.norm(r, axis=1)
        under = 1 - smooth(np.abs(y), half - 0.3, half + 3.2)
        puff = 0.22 * np.exp(-((np.abs(y) - half - 2.2) / 1.3) ** 2)
        want = n + (np.minimum(n * 0.3 + radius * 0.7, radius) - 0.03 - n) * under + puff
        self.v[on] += (r / np.maximum(n, 1e-6)[:, None] * (want - n)[:, None])[on]
        return c, a


def nail(hand, finger, length=11.5, beyond=2.6, spread=58):
    """A manicured nail: a smooth plate fitted to the finger's own curve, almond-shaped, a little longer than the tip."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromPolygons(hand.v.tolist(), hand.q.tolist())
    i = NAMES.index(finger)
    j = hand.joints[finger]
    a = unit(j[3] - j[2])
    tip = hand.v[np.argmin(hand.walk[i])]
    near = (hand.walk[i] > 4) & (hand.walk[i] < 14)
    up = unit(hand.normals(hand.v)[near & (hand.nailside[i] > 0.8)].mean(0))
    up = unit(up - (up @ a) * a)
    side = np.cross(a, up)
    k = (hand.walk[i] > 6) & (hand.walk[i] < 14)
    core = hand.v[k].mean(0)
    core = core + a * ((tip - core) @ a)                                        # on the axis, level with the fingertip
    th = np.radians(np.linspace(-spread - 8, spread + 8, 15))
    w = np.linspace(-length, -2.4, 9)
    P = []
    for y in w:
        for t in th:
            out = math.cos(t) * up + math.sin(t) * side
            hit = tree.ray_cast(Vector(core + a * y), Vector(out), 20)
            if hit[0]:
                P.append((y, t, hit[3]))
    y, t, r = np.array(P).T
    base = lambda y, t: np.stack([np.ones_like(y), y, y * y / 10, t * t, t, t * t * y / 10, t ** 4], -1)
    fit = np.linalg.lstsq(base(y, t), r, rcond=None)[0]
    U, W = np.meshgrid(np.linspace(-1, 1, 41), np.linspace(0, 1, 49))
    y = -length + W * (length + beyond)
    reach = np.where(W < 0.22, np.sqrt(np.clip(1 - (1 - W / 0.22) ** 2, 0, 1)) * 0.92 + 0.08, 1.0)       # round cuticle
    end = np.clip((W - 0.58) / 0.42, 0, 1)
    reach = reach * np.sqrt(np.clip(1 - end ** 2.6, 0.0, 1)) + 0.012
    t = np.radians(spread) * U * reach
    held = np.minimum(y, -2.6)
    r = (base(held.ravel(), t.ravel()) @ fit).reshape(y.shape) + (y - held) * (fit[1] * 0.4 - 0.05)
    r = r + 0.30 - 0.42 * np.abs(U) ** 4 * (1 - end) - 0.42 * np.clip(1 - W / 0.10, 0, 1) ** 2                # edges tucked into the skin
    p = core + y[..., None] * a + r[..., None] * (np.cos(t)[..., None] * up + np.sin(t)[..., None] * side)
    n, m = p.shape[:2]
    i, j = np.meshgrid(np.arange(n - 1), np.arange(m - 1), indexing="ij")
    f = np.stack([i * m + j, i * m + j + 1, (i + 1) * m + j + 1, (i + 1) * m + j], -1).reshape(-1, 4)
    return p.reshape(-1, 3), f


# ---------------------------------------------------------------- skin
def skin(w):
    """w: the worlds module, for its small node helpers."""
    m, n, l, b = w.principled("skin", (0.6, 0.36, 0.27), 0.46, 0.50, Subsurface_Weight=1.0, Subsurface_Scale=0.42)
    b.inputs["Subsurface Radius"].default_value = (3.67, 1.37, 0.68)
    math_ = lambda op, a, c=None: w.math_node(n, l, op, a, c)

    def attr(name, kind="Fac"):
        a = n.new("ShaderNodeAttribute")
        a.attribute_name = name
        return a.outputs[kind]

    def noise(scale, detail=3, distortion=0.0, stretch=None):
        z = n.new("ShaderNodeTexNoise")
        z.inputs["Scale"].default_value, z.inputs["Detail"].default_value, z.inputs["Distortion"].default_value = scale, detail, distortion
        l.new(attr("rest", "Vector"), z.inputs["Vector"])
        return z.outputs[0]

    def mix(fac, a, c):
        x = n.new("ShaderNodeMix")
        x.data_type = "RGBA"
        l.new(fac, x.inputs["Factor"])
        for sock, v in ((x.inputs[6], a), (x.inputs[7], c)):
            if isinstance(v, tuple):
                sock.default_value = (*v, 1)
            else:
                l.new(v, sock)
        return x.outputs[2]

    tone = w.ramp(n, l, noise(0.045, 5, 0.6), [(0.32, (0.600, 0.375, 0.285)), (0.68, (0.735, 0.530, 0.430))])
    freckle = math_("MULTIPLY", w.ramp(n, l, noise(0.55, 2), [(0.62, (0, 0, 0)), (0.74, (1, 1, 1))]), 0.16)
    tone = mix(freckle, tone, (0.40, 0.20, 0.13))
    tone = mix(math_("MULTIPLY", attr("blush"), math_("MULTIPLY", noise(0.13, 4), 1.9)), tone, (0.66, 0.270, 0.215))
    vein = w.veins(n, l, 0.030, 0.045, 5.0, (1.0, 0.45, 1.0), 0.6)[0]
    tone = mix(math_("MULTIPLY", math_("MULTIPLY", vein, attr("back")), 0.17), tone, (0.36, 0.33, 0.36))
    l.new(tone, b.inputs["Base Color"])
    l.new(math_("ADD", 0.27, math_("MULTIPLY", noise(0.9, 4), 0.24)), b.inputs["Roughness"])

    # relief in millimetres: the fine lattice of the skin, wrinkles over the knuckles, creases under the joints
    lattice = n.new("ShaderNodeTexVoronoi")
    lattice.feature = "DISTANCE_TO_EDGE"
    warp = n.new("ShaderNodeVectorMath")
    warp.operation = "ADD"
    wob = n.new("ShaderNodeTexNoise")
    wob.inputs["Scale"].default_value = 0.8
    l.new(attr("rest", "Vector"), wob.inputs["Vector"])
    l.new(attr("rest", "Vector"), warp.inputs[0])
    l.new(wob.outputs["Color"], warp.inputs[1])
    l.new(warp.outputs[0], lattice.inputs["Vector"])
    lattice.inputs["Scale"].default_value = 1.15
    fine = math_("MULTIPLY", math_("MINIMUM", lattice.outputs[0], 0.20), 0.10)
    fine = math_("ADD", fine, math_("MULTIPLY", noise(2.6, 4), 0.035))
    a = math_("ADD", attr("fold"), math_("MULTIPLY", math_("SUBTRACT", noise(0.32, 3), 0.5), 3.4))
    groove = math_("POWER", math_("ADD", 0.5, math_("MULTIPLY", math_("COSINE", math_("MULTIPLY", a, 2 * math.pi / 1.55)), 0.5)), 3.0)
    back = math_("MULTIPLY", math_("MULTIPLY", groove, attr("knuckle")), -0.085)
    bell = lambda x, c, r: math_("EXPONENT", math_("MULTIPLY", math_("POWER", math_("DIVIDE", math_("SUBTRACT", x, c), r), 2.0), -1.0))
    under = math_("ADD", bell(a, 0.0, 0.42), math_("MULTIPLY", bell(a, 1.7, 0.30), 0.45))
    under = math_("MULTIPLY", math_("MULTIPLY", under, attr("under")), -0.42)
    palm = math_("MULTIPLY", attr("lines"), -0.55)
    h = fine
    for x in (back, under, palm):
        h = math_("ADD", h, x)
    bump = n.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 1.0, 1.0
    l.new(h, bump.inputs["Height"])
    l.new(bump.outputs[0], b.inputs["Normal"])
    return m


def dress(hand, w, place, parent, polish=(0.56, 0.235, 0.205)):
    """Puts the posed hand into the scene. place: 4x4 from the hand's frame to the parent's."""
    from mathutils import Matrix
    o = w.mesh("hand", hand.v, hand.q, skin(w))
    own = hand.walk.argmin(0)
    d = hand.walk.min(0)
    joints = np.array([JOINTS[k][:2] for k in NAMES], float)[own]
    side = d[:, None] - joints
    k = np.abs(side).argmin(1)
    fold = side[np.arange(len(d)), k]
    free = 1 - smooth(d, joints[:, 1] + 10, joints[:, 1] + 16)
    back, front = smooth(hand.back, 0.15, 0.75), smooth(-hand.back, -0.05, 0.5)
    thumb = own == 0                                                            # its back looks sideways
    knuckle = np.exp(-(fold / np.where(k == 1, 5.5, 3.6)) ** 2) * np.where(k == 1, 1.0, 0.7) * free * back
    under = np.exp(-(fold / 4.0) ** 2) * free * front
    mcp = np.zeros(len(d))
    for name in NAMES[1:]:
        mcp += np.exp(-(np.linalg.norm(hand.rest - hand.rest_joints[name][0], axis=1) / 11) ** 2)
    blush = 0.55 * np.exp(-(d / 13) ** 2) + 0.42 * np.exp(-(fold / 7) ** 2) * free * back + 0.30 * mcp * back + 0.34 * front * (0.55 + 0.45 * smooth(np.hypot(hand.rest[:, 0], hand.rest[:, 1] + 38), 14, 38))
    data = dict(rest=hand.rest, fold=fold, knuckle=np.where(thumb, knuckle * 0.6, knuckle), under=np.where(thumb, under * 0.5, under),
                blush=np.clip(blush, 0, 1), back=back, lines=hand.lines)
    for name, v in data.items():
        at = o.data.attributes.new(name, "FLOAT_VECTOR" if np.ndim(v) == 2 else "FLOAT", "POINT")
        at.data.foreach_set("vector" if np.ndim(v) == 2 else "value", np.asarray(v, np.float32).ravel())
    sub = o.modifiers.new("fine", "SUBSURF")
    sub.levels = sub.render_levels = 1
    lacquer = w.principled("polish", polish, 0.16, 0.5, Coat_Weight=1.0, Coat_Roughness=0.02, Subsurface_Weight=0.25, Subsurface_Scale=0.3)[0]
    parts = [o]
    for name in NAMES:
        p, f = nail(hand, name, *((13.5, 2.4, 60) if name == "thumb" else (9.0, 2.0, 56) if name == "little" else (11.0, 2.6, 57)))
        x = w.mesh("nail", p, f, lacquer)
        t = x.modifiers.new("t", "SOLIDIFY")
        t.thickness, t.offset = 0.35, 0
        parts.append(x)
    for x in parts:
        x.parent = parent
        x.matrix_local = Matrix(place.tolist())
    return parts



# ---------------------------------------------------------------- the two places
def lights(w, warm=(1, 0.935, 0.87)):
    w.panel((-190, 10, 150), (0, -10, 0), 70, 70, 13.0, warm)                  # a big soft window from the left
    w.panel((170, 120, 120), (0, 0, 0), 40, 150, 6.5, (0.93, 0.96, 1))           # a rim from behind on the right
    w.panel((40, -160, 170), (0, 0, 0), 70, 70, 1.1, (1, 0.95, 0.92))


def backdrop(w, elevation, stops, away=520, size=2000, shift=(60, 60)):
    """A far wall square to a camera that looks down: a soft pool of light on it."""
    e = math.radians(elevation)
    o = w.glow("wall", (0, 0, 0), size, stops, True)
    o.rotation_euler = (math.radians(90) - e, 0, 0)
    o.location = (shift[0], away * math.cos(e) + shift[1] * math.sin(e), -away * math.sin(e) + shift[1] * math.cos(e))


def worn(w):
    """On the ring finger of a resting hand; soft evening room behind."""
    root = bpy.data.objects["jewel"]
    h = Hand().pose({"index": (4, 12, 30, 24), "middle": (1, 5, 24, 20), "ring": (-3, 2, 17, 16), "little": (-7, 5, 25, 25), "thumb": (52, 24, 26, 24)})
    c, a = h.fit("ring", 66, root["inner"], 1.9)
    up = np.array([0, 0, 1.0])
    up = unit(up - (up @ a) * a)
    R = np.array([np.cross(-a, up), -a, up])                                    # finger along the ring's axis, its back under the head
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = R, np.array([0, 0, root["hole"]]) - R @ c
    dress(h, w, M, root)
    from mathutils import Matrix
    w.LIVE["rest"] = Matrix.Translation((0, 0, -root["hole"]))
    lights(w)
    backdrop(w, 42, [(0.0, (0.150, 0.092, 0.066)), (0.11, (0.085, 0.050, 0.036)), (0.27, (0.026, 0.015, 0.011)), (0.5, (0.008, 0.005, 0.004))])
    return dict(ambient=(0.040, 0.035, 0.034), sink=0)




def lies(root):
    """How this jewel comes to rest on its side: the face of its convex hull it would settle on. Rotation, 3x3."""
    from scipy.spatial import ConvexHull
    pts = np.concatenate([np.array([o.matrix_local @ v.co for v in o.data.vertices]) for o in root.children if o.type == "MESH"])
    ring = np.array([root.children[0].matrix_local @ v.co for v in root.children[0].data.vertices])
    pts = pts[ConvexHull(pts).vertices]
    hull, heavy = ConvexHull(pts), ring.mean(0) * [1, 0.2, 1]
    best = None
    for n, d in {tuple(np.round(e, 3)): (e[:3], e[3]) for e in hull.equations}.values():
        if abs(n[1]) < 0.55 or n[1] < 0:                                        # on its side, finger axis roughly upright
            continue
        flat = pts[np.abs(pts @ n + d) < 0.06]
        u = unit(np.cross(n, [1, 0, 0.1]))
        p = np.c_[(flat - heavy) @ u, (flat - heavy) @ np.cross(n, u)]
        gap = np.sort(np.arctan2(p[:, 1], p[:, 0]))
        gap = np.diff(np.r_[gap, gap[0] + 2 * np.pi]).max()                     # under pi: the weight is over the support
        if best is None or gap < best[0]:
            best = (gap, n)
    down = best[1]
    head = np.array([0, 0, 1.0])
    head = unit(head - (head @ down) * down)
    return np.array([np.cross(head, down), -head, -down]), best[0] / np.pi       # rows: right, away from the camera, up


def crease(hand, points, width):
    """Marks a line across the palm, a smooth curve through points (x, y) of the hand's own frame."""
    p = np.array(points, float)
    t = np.linspace(0, 1, len(p))
    c = np.stack([np.polyval(np.polyfit(t, p[:, k], len(p) - 1), np.linspace(0, 1, 200)) for k in (0, 1)], 1)
    d = np.linalg.norm(hand.rest[:, None, :2] - c[None], axis=2)
    k = d.argmin(1)
    fade = smooth(k / 199, 0, 0.12) * (1 - smooth(k / 199, 0.75, 1))
    hand.lines = np.maximum(hand.lines, np.exp(-(d.min(1) / width) ** 2) * fade * smooth(-hand.back, 0.1, 0.5))


def palm(w):
    """Resting in an open palm, lying the way this very jewel would settle."""
    from mathutils import Matrix, Vector
    from mathutils.bvhtree import BVHTree
    root = bpy.data.objects["jewel"]
    h = Hand()
    for line in (((-42, -26), (-18, -21), (4, -12), (12, 0)), ((27, -20), (8, -30), (-12, -41), (-30, -56)), ((28, -18), (12, -34), (5, -54), (8, -78))):
        crease(h, line, 0.85)
    h.pose({"index": (5, 16, 36, 26), "middle": (0, 20, 42, 28), "ring": (-4, 25, 48, 32), "little": (-10, 28, 50, 36), "thumb": (58, 22, 30, 28)})
    tilt = math.radians(16)                                                     # the palm looks a little towards the camera
    flip = np.array([[-1.0, 0, 0], [0, 1, 0], [0, 0, -1]])                      # back of the hand down, fingers away from us
    lean = np.array([[1, 0, 0], [0, math.cos(tilt), -math.sin(tilt)], [0, math.sin(tilt), math.cos(tilt)]])
    spin = math.radians(38)
    yaw = np.array([[math.cos(spin), -math.sin(spin), 0], [math.sin(spin), math.cos(spin), 0], [0, 0, 1]])
    R = lean @ yaw @ flip
    v = h.v @ R.T
    seat = np.array([-4.0, -24.0, 0])                                           # the hollow of the palm, below the middle finger
    k = (np.hypot(*(h.v - seat)[:, :2].T) < 11) & (h.v[:, 2] < h.v[np.hypot(*(h.v - seat)[:, :2].T) < 11][:, 2].mean())
    n, c = unit(h.normals(v)[k].mean(0)), v[k].mean(0)
    side, steady = lies(root)
    print("the ring lies on its side, support %.2f (under 1 is steady)" % steady)
    A = turn([0, 0, 1], n) @ side                                               # jewel -> room, lying on the palm's own slope
    skin_ = BVHTree.FromPolygons(v.tolist(), h.q.tolist())
    pts = np.concatenate([np.array([o.matrix_local @ q.co for q in o.data.vertices])[::7] for o in root.children if o.type == "MESH"]) @ A.T
    pts -= pts.mean(0)
    drop = []
    for q in pts[(pts @ n) < np.percentile(pts @ n, 40)]:
        hit = skin_.ray_cast(Vector(c + n * 40 + q), Vector(-n), 80)
        if hit[0]:
            drop.append(hit[3])
    lift = 40 - (np.sort(drop)[max(3, len(drop) // 400)] + 0.25)                # skin gives way a little under the metal
    mean = np.concatenate([np.array([o.matrix_local @ q.co for q in o.data.vertices])[::7] for o in root.children if o.type == "MESH"]).mean(0)
    rest = np.eye(4)
    rest[:3, :3], rest[:3, 3] = A, c + n * lift - A @ mean
    shift = -(c + n * 2)                                                        # the seat is the centre of the room
    rest[:3, 3] += shift
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = R, shift
    dress(h, w, np.linalg.inv(rest) @ M, root)
    w.LIVE["rest"] = Matrix(rest.tolist())
    lights(w)
    backdrop(w, 42, [(0.0, (0.150, 0.092, 0.066)), (0.11, (0.085, 0.050, 0.036)), (0.27, (0.026, 0.015, 0.011)), (0.5, (0.008, 0.005, 0.004))])
    return dict(ambient=(0.040, 0.035, 0.034), sink=0)


# how each move sees the hand: turn of the hand, camera height, camera side, distance, all from -> to
LOOK = {"worn": (-6, -16, -8), "palm": (0, 6, 0)}
SEEN = {"worn": {"turn": ((50, 34), (46, 46), (0, 0), (276, 262)), "arc": ((42, 42), (44, 44), (-17, 15), (268, 268)),
                 "descend": ((46, 38), (72, 42), (6, 0), (276, 264)), "slide": ((40, 46), (42, 42), (0, 0), (262, 262)),
                 "wake": ((46, 38), (44, 44), (0, 0), (270, 262)), "focus": ((50, 40), (44, 44), (0, 0), (270, 262)),
                 "close": ((30, 46), (34, 42), (0, 0), (112, 104)), "rise": ((34, 50), (16, 52), (0, 0), (116, 104)),
                 "band": ((74, 50), (30, 34), (0, 0), (120, 108))}}
SEEN["palm"] = {"turn": ((14, -6), (44, 44), (0, 0), (246, 232)), "arc": ((4, 4), (44, 44), (-17, 15), (236, 236)),
                "descend": ((10, 2), (74, 42), (6, 0), (246, 234)), "slide": ((2, 8), (42, 42), (0, 0), (232, 232)),
                "wake": ((10, 2), (44, 44), (0, 0), (238, 230)), "focus": ((12, 2), (44, 44), (0, 0), (238, 230)),
                "close": ((-8, 10), (30, 40), (0, 0), (112, 104)), "rise": ((-6, 12), (18, 54), (0, 0), (114, 104)),
                "band": ((34, 10), (28, 34), (0, 0), (118, 108))}
SEEN["worn"]["wide"], SEEN["palm"]["wide"] = SEEN["worn"]["turn"], SEEN["palm"]["arc"]


def pose(world, move, t, root, cam, w, aim, light, twinkle):
    from mathutils import Matrix, Vector
    ease = lambda x: (lambda c: c * c * (3 - 2 * c))(max(0.0, min(1.0, x)))
    glide = 0.5 * t + 0.5 * ease(t)
    yaw, high, side, far = (a + (b - a) * glide for a, b in SEEN[world][move])
    near = move in w.NEAR
    rest = w.LIVE["rest"]                                                       # how the jewel sits before the shot turns it
    root.matrix_world = Matrix.Rotation(math.radians(yaw), 4, "Z") @ rest
    bpy.context.view_layer.update()
    stone = root.matrix_world @ Vector(root["focus"])
    twinkle(-14 + 28 * t)
    light(-20 + 34 * t, 0.85, 1)
    for f in w.LIVE.get("clock", ()):
        f(t, side)
    look = stone + Vector((0, 0, -3.0 if world == "worn" else -1.0)) if near else Matrix.Rotation(math.radians(yaw), 4, "Z") @ Vector(LOOK[world])
    if move == "slide":
        look = look + Vector((22 - 40 * glide, 0, 0)) * 0.45
    e, a = math.radians(high), math.radians(side)
    loc = look + far * Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    if move == "slide":
        loc.x = 22 - 40 * glide
    focus, blur = stone, 1.9 if near else 3.2
    if move == "focus":
        pull = ease(t / 0.45)
        focus, blur = stone + (loc - stone) * 0.32 * (1 - pull), 11 + (blur - 11) * pull
    if move == "wake":
        up = ease((t - 0.10) / 0.60)
        light(-60 + 64 * ease(t / 0.9), 0.85 * ease((t - 0.08) / 0.45), ease(t / 0.30))
        w.LIVE["fill"].default_value = up
        for lamp in w.LIVE["lamps"]:
            lamp(up)
    aim(cam, loc, look, 88 if near else 62, focus, 1)
    w.aperture(cam, blur)


if __name__ == "__main__":
    h = Hand()
    print(h.angles())
    for s in (56, 60, 64, 68, 72):
        c, a, r = h.section("ring", s)
        print(s, c.round(1), a.round(2), r.mean().round(2), r.min().round(2), r.max().round(2))
