#!/usr/bin/env python3
"""A clean solitaire modelled in code, written the way CAD exports look: metal and stone as separate closed bodies
in one STL, in mm. Used to test prepare_ring.py on precise geometry.    python video/sample_cad_ring.py ring.stl
"""
import sys

import numpy as np
import trimesh
from scipy.interpolate import CubicSpline

from prepare_ring import round_brilliant

INNER, STONE = 17.19 / 2, 6.4


def tube(points, radii, n=48):
    """Round bar along a planar curve, closed by balls at both ends."""
    p = np.asarray(points, float)
    t = np.gradient(p, axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    side = np.cross(t[len(t) // 2], [0, 1.0, 0])
    side /= np.linalg.norm(side)
    up = np.cross(side, t)
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    rings = p[:, None] + np.asarray(radii)[:, None, None] * (np.cos(a)[None, :, None] * side + np.sin(a)[None, :, None] * up[:, None])
    v = np.vstack([rings.reshape(-1, 3), p[:1], p[-1:]])
    f = []
    for i in range(len(p) - 1):
        for k in range(n):
            q, r = i * n + k, i * n + (k + 1) % n
            f += [[q, r, q + n], [r, r + n, q + n]]
    s, e = len(v) - 2, len(v) - 1
    for k in range(n):
        f += [[s, (k + 1) % n, k], [e, e - 1 - n + k, e - 1 - n + (k + 1) % n]]
    m = trimesh.Trimesh(v, f)
    m.fix_normals()
    balls = [trimesh.creation.icosphere(5, r) for r in (radii[0], radii[-1])]
    balls[0].apply_translation(p[0])
    balls[1].apply_translation(p[-1])
    return [m] + balls


def band(n=720, k=96):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ph = np.linspace(0, 2 * np.pi, k, endpoint=False)
    top = np.clip((np.sin(th) - 0.1) / 0.9, 0, 1) ** 1.6             # slimmer toward the head
    half_w, thick = 1.25 - 0.35 * top, 1.75 - 0.15 * top
    c, s = np.cos(ph), np.sin(ph)
    zc = np.sign(s) * np.abs(s) ** 0.85
    out = np.where(c > 0, c, 0.28 * c)                                # domed outside, soft comfort-fit inside
    r = INNER + 0.28 * 0.62 + thick[:, None] * 0.78 * out + 0.0
    r = np.maximum(r, INNER)
    v = np.stack([r * np.cos(th)[:, None], r * np.sin(th)[:, None], half_w[:, None] * zc], -1).reshape(-1, 3)
    i, j = np.meshgrid(np.arange(n), np.arange(k), indexing="ij")
    q = lambda a, b: ((a % n) * k + b % k).ravel()
    m = trimesh.Trimesh(v, np.vstack([np.c_[q(i, j), q(i + 1, j), q(i, j + 1)], np.c_[q(i + 1, j), q(i + 1, j + 1), q(i, j + 1)]]))
    m.fix_normals()
    return m


def torus(y, major, minor):
    m = trimesh.creation.torus(major, minor, major_sections=160, minor_sections=40)
    m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    m.apply_translation([0, y, 0])
    return m


def ring():
    girdle = INNER + 4.05
    rs = STONE / 2
    base = INNER + 0.75
    # one smooth curve per prong: out of the band, up beside the stone, and folding over the crown as a claw
    knots = np.array([[0.62, base], [1.62, INNER + 1.95], [2.72, girdle - 0.95], [rs + 0.14, girdle - 0.02],
                      [rs - 0.10, girdle + 0.52], [rs - 0.62, girdle + 0.80]])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(knots, axis=0).T))]
    curve = CubicSpline(s, knots)(np.linspace(0, s[-1], 110))
    prong_r = lambda y: np.interp(y, curve[:80, 1], curve[:80, 0])
    parts = [band()]
    for d in (45, 135, 225, 315):
        u = np.array([np.cos(np.radians(d)), 0, np.sin(np.radians(d))])
        path = [u * r + [0, y, 0] for r, y in curve]
        rad = np.interp(np.linspace(0, 1, len(path)), [0, 0.7, 1], [0.50, 0.44, 0.29])
        parts += tube(path, rad)
    for y, t in ((INNER + 1.75, 0.34), (girdle - 0.95, 0.30)):
        parts.append(torus(y, prong_r(y) - 0.02, t))
    metal = trimesh.boolean.union(parts, engine="manifold")
    finger = trimesh.creation.cylinder(INNER, 12, sections=720)
    metal = trimesh.boolean.difference([metal, finger], engine="manifold")
    stone = round_brilliant(STONE)
    stone.apply_translation([0, girdle, 0])
    return metal, stone


if __name__ == "__main__":
    metal, stone = ring()
    print("metal closed:", metal.is_watertight, "bodies", metal.body_count, "faces", len(metal.faces), "mm3 %.0f" % metal.volume)
    trimesh.util.concatenate([metal, stone]).export(sys.argv[1])
