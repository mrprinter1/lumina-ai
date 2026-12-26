#!/usr/bin/env python3
"""Assemble and set the BF-009.1 ring: its STL holds the band and the head apart, unset, as cast.

    python video/set_bf009.py BF-009.1_STL.stl work/
Finished the way a setter would: peg cut flush, stones seated in their cups, prongs shortened, claws bent over the stone.
"""
import os
import sys

import bpy  # noqa: F401  (makes mathutils importable)
import numpy as np
import trimesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from prepare_ring import polish_normals, round_brilliant, write_info

PAV = np.tan(np.radians(40.8))
unit = lambda v: np.asarray(v, float) / np.linalg.norm(v)


def bvh(m):
    return BVHTree.FromPolygons([tuple(v) for v in m.vertices], [tuple(map(int, f)) for f in m.faces])


def frame(a):
    u = unit(np.cross(a, [0.3, 1, 0.2]))
    return u, np.cross(a, u)


def fit_prongs(m, tips, axis):
    """Exact axis, centre lines and tip heights of a group of straight round prongs, from approximate tips."""
    c, n, area = m.triangles_center, m.face_normals, m.area_faces
    a = unit(axis)
    near = [np.where(np.linalg.norm(c - t, axis=1) < 0.9)[0] for t in tips]
    for _ in range(12):
        side = np.concatenate([k[np.abs(n[k] @ a) < 0.2] for k in near])
        w = area[side][:, None]
        val, vec = np.linalg.eigh((n[side] * w).T @ n[side])
        a = vec[:, 0] * np.sign(vec[:, 0] @ a)
    u, v = frame(a)
    lines = []
    for t in tips:
        p = np.array([t @ u, t @ v])
        q, along = np.c_[m.vertices @ u, m.vertices @ v], (m.vertices - t) @ a
        nv = m.vertex_normals @ a
        for r in (0.45, 0.38, 0.35, 0.35):
            k = np.where((np.hypot(*(q - p).T) < r) & (np.abs(nv) < 0.2) & (along < 0.5) & (along > -1.2))[0]
            if len(k) < 6:
                raise SystemExit('no prong near %s' % np.round(t, 2))
            A = np.c_[2 * q[k], np.ones(len(k))]
            s = np.linalg.lstsq(A, (q[k] ** 2).sum(1), rcond=None)[0]
            p = s[:2]
        rad = np.sqrt(max(s[2] + p @ p, 0))
        col = np.hypot(*(np.c_[m.vertices @ u, m.vertices @ v] - p).T) < rad * 1.02
        h = m.vertices[col] @ a
        lines.append((p, rad, h[np.abs(h - t @ a) < 0.6].max()))
    return a, u, v, lines


def seat(m, tree, tips, axis, bite=0.45, above=0.0):
    """Stone for a cup: as wide as the prongs allow, as deep as the cup allows."""
    a, u, v, lines = fit_prongs(m, tips, axis)
    pts = np.array([p for p, _, _ in lines])
    A = np.c_[2 * pts, np.ones(len(pts))]
    s = np.linalg.lstsq(A, (pts ** 2).sum(1), rcond=None)[0]
    centre, ring = s[:2], np.sqrt(s[2] + s[:2] @ s[:2])
    prong = np.mean([r for _, r, _ in lines])
    R = ring - prong * bite
    top = max(h for _, _, h in lines)
    need = []
    for rho in np.linspace(0.15, R, 14):
        for t in np.linspace(0, 2 * np.pi, 48, endpoint=False):
            q = centre + rho * np.array([np.cos(t), np.sin(t)])
            if min(np.linalg.norm(q - p) for p in pts) < prong * 1.35:
                continue
            o = q[0] * u + q[1] * v + (top + 1) * a
            hit = tree.ray_cast(Vector(o), Vector(-a), 4)
            if hit[0]:
                need.append(top + 1 - hit[3] + (R - rho) * PAV)
    girdle = np.percentile(need, 97) + 0.03 + above
    print("  stone %.2f mm  axis %s  prong r %.2f ring %.2f  tips %.2f above girdle" % (2 * R, a.round(2), prong, ring, top - girdle))
    stone = round_brilliant(2 * R)
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2] = u, a, np.cross(u, a)
    M[:3, 3] = centre[0] * u + centre[1] * v + girdle * a
    stone.apply_transform(M)
    return stone, dict(a=a, u=u, v=v, lines=lines, girdle=girdle, R=R)


def shorten(m, s, over):
    """Cut the cast prongs to `over` mm above the girdle, keeping their rounded tips, and lean them onto the crown."""
    V = m.vertices.copy()
    a, u, v = s["a"], s["u"], s["v"]
    q, h = np.c_[V @ u, V @ v], V @ a
    centre = np.mean([p for p, _, _ in s["lines"]], axis=0)
    for p, r, top in s["lines"]:
        k = np.where((np.hypot(*(q - p).T) < r * 1.15) & (h > s["girdle"] - 0.35) & (h < top + 0.05))[0]
        cut = top - (s["girdle"] + over)
        base, dome = s["girdle"] - 0.35, top - r
        new = np.where(h[k] > dome, h[k] - cut, base + (h[k] - base) * (dome - cut - base) / (dome - base)) if cut > 0 else h[k]
        lean = np.clip((new - s["girdle"]) / over, 0, 1)[:, None] ** 1.5 * 0.35 * r
        inward = (centre - p) / np.linalg.norm(centre - p)
        V[k] += (new - h[k])[:, None] * a + lean * (inward[0] * u + inward[1] * v)
    m.vertices = V


def bend_claws(head, girdle, R):
    """Fold the four long claws over the crown: an arc from just under the girdle, then along the facets."""
    V = head.vertices.copy()
    start, rho, limit, squeeze = girdle - 0.15, 1.05, np.radians(62), 0.80
    k = np.where(V[:, 2] > start)[0]
    az = np.round((np.degrees(np.arctan2(V[k, 1], V[k, 0])) - 45) / 90) * 90 + 45
    d = np.c_[np.cos(np.radians(az)), np.sin(np.radians(az))]
    rad = (V[k, :2] * d).sum(1)
    side = V[k, 1] * d[:, 0] - V[k, 0] * d[:, 1]
    line = 3.90                                                    # radius of the claw's centre line where it starts to bend
    t = (V[k, 2] - start) * squeeze
    ang = np.minimum(t / rho, limit)
    rest = np.maximum(t - rho * limit, 0)
    cr = line - rho * (1 - np.cos(ang)) - rest * np.sin(limit)
    cz = start + rho * np.sin(ang) + rest * np.cos(limit)
    off = rad - line
    r2, z2 = cr + off * np.cos(ang), cz + off * np.sin(ang)
    V[k] = np.c_[r2 * d[:, 0] - side * d[:, 1], r2 * d[:, 1] + side * d[:, 0], z2]
    head.vertices = V


def main():
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    band, head = sorted(trimesh.load(src).split(), key=lambda b: -b.area)
    head.apply_translation([0, -10, 0])                            # the file lays the head 10 mm aside; its peg then fits the hole
    peg_end = trimesh.creation.cylinder(8.02, 6, transform=trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]), sections=360)
    head = trimesh.boolean.difference([head, peg_end], engine="manifold")
    tb, th = bvh(band), bvh(head)
    stones, jobs = [], []

    polar = lambda deg, y, r: np.array([r * np.cos(np.radians(deg)), y, r * np.sin(np.radians(deg))])
    cups = [(49.5, [(44, 1.8), (55, 1.8), (49.5, 0)]), (130.5, [(136, -1.75), (125, -1.75), (130.5, 0)]),
            (-6, [(-12, -1.2), (-1.5, -0.7), (-4.5, -2.7)]), (186, [(192.3, 1.25), (181.5, 0.8), (184.6, 2.75)])]
    print("band")
    for deg, tips in cups:
        s, j = seat(band, tb, [polar(d, y, 10.9) for d, y in tips], polar(deg, 0, 1))
        stones.append(s)
        jobs.append((band, j, 0.42))

    ball = lambda az, el, r: np.array([0, 0, 12.4]) + r * np.array([np.cos(np.radians(el)) * np.cos(np.radians(az)),
                                                                    np.cos(np.radians(el)) * np.sin(np.radians(az)), np.sin(np.radians(el))])
    print("petals")
    for tips, down in (([(45, -10, 3.9), (34, -29.5, 3.75), (56, -29.5, 3.75)], -28),
                       ([(31.5, -38, 3.6), (58.5, -38, 3.6), (31.5, -58.5, 3.4), (58.5, -58.5, 3.4)], -56)):
        e = np.radians(down)
        first, j = seat(head, th, [ball(*t) for t in tips], [np.cos(e) * np.sqrt(0.5), np.cos(e) * np.sqrt(0.5), np.sin(e)])
        for q in range(4):                                         # the head repeats every quarter turn
            T = trimesh.transformations.rotation_matrix(np.pi / 2 * q, [0, 0, 1])
            s = first.copy()
            s.apply_transform(T)
            stones.append(s)
            jobs.append((head, dict(j, a=T[:3, :3] @ j["a"], u=T[:3, :3] @ j["u"], v=T[:3, :3] @ j["v"]), 0.28))

    # centre stone: claws hold it from outside, its pavilion rests on the inner edge of the ring
    R, need = 3.62, []
    for rho in np.linspace(1.5, R, 60):
        for t in np.radians(np.arange(-25, 26, 5)):
            hit = th.ray_cast(Vector((rho * np.cos(t), rho * np.sin(t), 16)), Vector((0, 0, -1)), 6)
            if hit[0]:
                need.append(16 - hit[3] + (R - rho) * PAV)
    girdle = max(need) + 0.03
    centre = round_brilliant(2 * R)
    centre.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    centre.apply_translation([0, 0, girdle])
    stones.append(centre)
    print("centre stone %.2f mm, girdle z %.2f, table z %.2f, claw tips z %.2f" % (2 * R, girdle, centre.bounds[1, 2], head.bounds[1, 2]))

    for m, j, over in jobs:
        shorten(m, j, over)
    bend_claws(head, girdle, R)
    # joined, not fused: a boolean would cut the clean CAD surfaces into slivers that show as specks in polished metal
    metal = trimesh.util.concatenate([band, head])
    print("%.0f mm3 of metal, %d stones" % (metal.volume, len(stones)))

    turn = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1.0]])   # finger axis Y -> Z, head Z -> Y
    metal.apply_transform(turn)
    shift = -metal.bounds.mean(axis=0)
    metal.apply_translation(shift)
    for s in stones:
        s.apply_transform(turn)
        s.apply_translation(shift)
    metal = trimesh.Trimesh(metal.vertices, metal.faces, process=False)
    metal.export(os.path.join(out, "ring.ply"))
    np.save(os.path.join(out, "normals.npy"), polish_normals(metal))
    write_info(out, metal.bounds, stones, 2 * 7.955)


if __name__ == "__main__":
    main()
