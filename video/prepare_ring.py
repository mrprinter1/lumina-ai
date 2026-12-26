#!/usr/bin/env python3
"""Ring file (3DM, STL, OBJ, GLB, PLY, 3MF) -> render-ready PLYs for render.py: ring.ply (mm, finger axis Z, head +Y) and stone.ply.

    python video/prepare_ring.py ring.3dm work/ [--stones stones.stl] [--inner-diameter 17.19]

Stones that are separate bodies in the file are recognised and kept; if there are none, a round brilliant is seated
between the prongs. Generated models are low-pass filtered to hide voxel terraces that polished metal would show.
This copy is for pictures only; production uses the untouched STL.
"""
import argparse
import json
import os
import sys

import numpy as np
import scipy.sparse as sp
import trimesh
from scipy.sparse.linalg import splu
from scipy.spatial import ConvexHull, HalfspaceIntersection, cKDTree

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app.ring import postprocess as pp  # noqa: E402


def fair(mesh, wavelength_mm):
    """Remove surface waves shorter than wavelength_mm: solve (I + (tL)^2) x = x0."""
    n, e, h = len(mesh.vertices), mesh.edges_unique, mesh.edges_unique_length.mean()
    adj = sp.coo_matrix((np.ones(len(e) * 2), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (n, n)).tocsr()
    lap = sp.identity(n) - sp.diags(1 / np.asarray(adj.sum(1)).ravel()) @ adj
    t = 1 / ((2 * np.pi / wavelength_mm) ** 2 * h * h / 4)
    # solved directly: iterative solvers stall on strong smoothing and leave grooves in the band
    solve = splu((sp.identity(n) + t * t * (lap.T @ lap)).tocsc(), permc_spec="MMD_AT_PLUS_A", options={"SymmetricMode": True}).solve
    out = mesh.copy()
    out.vertices = solve(np.asarray(mesh.vertices))
    return out


def round_brilliant(diameter, table=0.57, crown_deg=34.5, pavilion_deg=40.8, girdle=0.03):
    """57-facet round brilliant. Y up, girdle centred on y=0. Facets are the planes of a real cut."""
    hc = (1 - table) * np.tan(np.radians(crown_deg))
    hp = np.tan(np.radians(pavilion_deg))
    g = girdle  # half thickness, in units of the radius
    pt = lambda r, deg, y: np.array([r * np.cos(np.radians(deg)), y, r * np.sin(np.radians(deg))])
    c22 = np.cos(np.radians(22.5))
    planes = [(np.array([0, 1.0, 0]), g + hc)]

    def through(a, b, c):
        n = np.cross(b - a, c - a)
        n /= np.linalg.norm(n)
        n = n if n @ a > 0 else -n
        planes.append((n, n @ a))

    rs = table * c22 + 0.5 * (1 - table * c22)          # star facets reach half way to the girdle
    ys = g + hc * (1 - (rs * c22 - table) / (1 - table))
    rl = 0.22                                            # lower halves cover ~78% of the pavilion
    yl = -g - hp * (1 - rl * c22)
    for k in range(8):
        a = 45 * k
        through(pt(table, a, g + hc), pt(1, a, g), pt(rs, a + 22.5, ys))                       # bezel
        through(pt(table, a, g + hc), pt(table, a + 45, g + hc), pt(rs, a + 22.5, ys))         # star
        through(pt(0, 0, -g - hp), pt(1, a, -g), pt(rl, a + 22.5, yl))                         # pavilion main
        for s in (0, 1):
            m = a + 22.5
            e = a + 45 * s
            through(pt(rs, m, ys), pt(1, e, g), pt(1, m, g))                                   # upper half
            through(pt(rl, m, yl), pt(1, e, -g), pt(1, m, -g))                                 # lower half
    for k in range(96):
        planes.append((pt(1, 360 * k / 96, 0), 1.0))
    hs = np.array([[*n, -d] for n, d in planes])
    v = HalfspaceIntersection(hs, np.zeros(3)).intersections
    v = v[np.unique(np.round(v, 6), axis=0, return_index=True)[1]]
    m = trimesh.Trimesh(v, ConvexHull(v).simplices, process=True)
    m.fix_normals()
    m.apply_scale(diameter / 2)
    return m


def polish_normals(m, k=96, crease_deg=30, seed=1):
    """Shading normals for each triangle corner, measured from the surface around it instead of from its triangles.

    CAD exports are full of needle-thin triangles whose own normals are noise; polished metal shows them as specks.
    The shape is untouched. Neighbours across an edge sharper than crease_deg are left out, so edges stay crisp."""
    count = int(min(1_600_000, max(300_000, m.area * 1800)))
    pts, src = trimesh.sample.sample_surface(m, count, seed=seed)
    nrm = m.face_normals[src]
    tree = cKDTree(pts)
    crease = np.cos(np.radians(crease_deg))
    tri = m.triangles
    height = 2 * m.area_faces / np.maximum(np.linalg.norm(tri - np.roll(tri, 1, axis=1), axis=2).max(1), 1e-12)
    own = m.face_normals.copy()
    thin = np.where(height < 0.03)[0]                               # these borrow the direction of the surface they lie in
    if len(thin):
        _, i = tree.query(m.triangles_center[thin], k=24, workers=-1)
        agree = np.einsum("aij,akj->aik", nrm[i], nrm[i]).clip(crease, 1).sum(2)
        same = np.einsum("aij,aj->ai", nrm[i], own[thin]) > 0
        own[thin] = nrm[i[np.arange(len(thin)), np.where(same, agree, 0).argmax(1)]]
    out = np.empty((len(m.faces) * 3, 3), np.float32)
    corners = (tri * 0.999 + m.triangles_center[:, None] * 0.001).reshape(-1, 3)
    ref = np.repeat(own, 3, axis=0)
    for a in range(0, len(corners), 60000):
        d, i = tree.query(corners[a:a + 60000], k=k, distance_upper_bound=0.22, workers=-1)
        far = i == len(pts)
        n = nrm[np.where(far, 0, i)]
        w = np.where(far, 0, 1 - (d / 0.22).clip(0, 1) ** 2) * (np.einsum("aij,aj->ai", n, ref[a:a + 60000]) > crease)
        v = np.einsum("ai,aij->aj", w, n) + 1e-6 * ref[a:a + 60000]
        out[a:a + 60000] = v / np.linalg.norm(v, axis=1)[:, None]
    return out


def is_stone(body):
    """Cut stones are convex and made of a limited number of flat facets; metal parts are neither."""
    if len(body.faces) < 12 or body.extents.min() < 0.05 * body.extents.max():
        return False
    if body.volume < 0.95 * body.convex_hull.volume:
        return False
    groups = body.facets_area
    flat = np.sort(groups)[::-1][:150].sum() if len(groups) else 0
    return flat > 0.8 * body.area


def load_cad(path, stones_path=None):
    """(metal, stones or None) from a file where parts are separate closed bodies; (None, None) if it isn't one."""
    mesh = pp.geometry_only(pp.load_mesh(path))
    bodies = [b for b in mesh.split(only_watertight=False) if len(b.faces) > 3]
    if stones_path:
        return mesh, pp.geometry_only(pp.load_mesh(stones_path))
    stones = [b for b in bodies if b.is_watertight and is_stone(b)]
    if stones:
        metal = [b for b in bodies if not any(b is s for s in stones)]
        if metal:
            return trimesh.util.concatenate(metal), trimesh.util.concatenate(stones)
    return None, None


def same_move(before, after, other):
    """Apply to `other` the move that took mesh `before` to `after` (same vertex order)."""
    pick = np.linspace(0, len(before.vertices) - 1, 500).astype(int)
    a = np.c_[before.vertices[pick], np.ones(len(pick))]
    move = np.linalg.lstsq(a, after.vertices[pick], rcond=None)[0]
    out = other.copy()
    out.vertices = np.c_[other.vertices, np.ones(len(other.vertices))] @ move
    return out


def write_info(out, metal, stones, inner):
    info = {"inner_mm": round(inner, 2), "ring_bounds": metal.round(2).tolist(), "stones": 0}
    if stones:
        trimesh.util.concatenate(stones).export(os.path.join(out, "stone.ply"))
        main_stone = max(stones, key=lambda b: b.volume)
        info.update(stones=len(stones), main_stone_mm=main_stone.extents.round(2).tolist(),
                    main_stone_bounds=main_stone.bounds.tolist(),
                    stone_centres=[b.centroid.round(3).tolist() for b in stones])
    json.dump(info, open(os.path.join(out, "info.json"), "w"), indent=1)
    print(info)


def from_rhino(path, out):
    """Rhino files need no guessing or repair: exact normals, real stones, true size. Only turn them our way."""
    import read_3dm
    v, n, f, stones = read_3dm.load(path)
    radius = [np.hypot(*np.delete(v, k, 1).T).min() for k in range(3)]     # the finger hole is empty around its axis
    k = int(np.argmax(radius))
    if radius[k] < 5:
        sys.exit("No finger hole around the origin of this file; export the ring as STL and try that.")
    turn = np.eye(4)
    turn[:3, :3] = {0: [[0, 1, 0], [0, 0, 1], [1, 0, 0]], 1: [[1, 0, 0], [0, 0, 1], [0, -1, 0]], 2: np.eye(3)}[k]
    v = trimesh.transform_points(v, turn)
    for s in stones:
        s.apply_transform(turn)
    head = max(stones, key=lambda b: b.volume).centroid if stones else v[np.argmax(np.hypot(v[:, 0], v[:, 1]))]
    spin = trimesh.transformations.rotation_matrix(np.pi / 2 - np.arctan2(head[1], head[0]), [0, 0, 1])
    v = trimesh.transform_points(v, spin)
    centre = (v.min(0) + v.max(0)) / 2
    v -= centre
    n = n @ (spin @ turn)[:3, :3].T
    for s in stones:
        s.apply_transform(spin)
        s.apply_translation(-centre)
    trimesh.Trimesh(v, f, process=False).export(os.path.join(out, "ring.ply"), vertex_normal=False)
    np.save(os.path.join(out, "normals.npy"), n.astype(np.float32))
    write_info(out, np.array([v.min(0), v.max(0)]), stones, 2 * radius[k])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ring")
    ap.add_argument("out")
    ap.add_argument("--stones", help="separate file with the stones, in the same position as the ring")
    ap.add_argument("--no-stone", action="store_true", help="a plain band: add nothing")
    ap.add_argument("--inner-diameter", type=float, help="mm; default: keep the file's size if it is a plausible ring")
    ap.add_argument("--stone-diameter", type=float, help="mm; default: what the prongs can hold")
    ap.add_argument("--smooth", type=float, help="wavelength to remove, mm. Default: 1.2 for generated models, 0 for CAD")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if a.ring.lower().endswith(".3dm"):
        return from_rhino(a.ring, a.out)

    m, stones = load_cad(a.ring, a.stones)
    if m is not None:
        print("CAD file: %d stone(s) found" % stones.body_count)
        smooth = a.smooth or 0
    else:
        raw = pp.load_mesh(a.ring)
        # generated models carry a texture; CAD exports don't
        smooth = a.smooth if a.smooth is not None else (1.2 if raw.visual.kind == "texture" else 0)
        m, note = pp.prepare(raw)
        print(note)
    src, m = m, m.copy()
    m = pp.align_axis_to_z(m, pp.pick_axis(m, "auto"))
    m.apply_translation(-m.bounds.mean(axis=0))
    inner = pp.inner_diameter(m)
    want = a.inner_diameter or (inner if 13 <= inner <= 24 else 17.19)
    m.apply_scale(want / inner)
    m = pp.head_to_plus_y(m)
    m.apply_translation(-m.bounds.mean(axis=0))
    if stones is not None:
        stones = same_move(src, m, stones)
    if smooth:
        fine, strong = fair(m, smooth), fair(m, smooth * 3)
        # the plain band can take three times more smoothing than the prongs and seat
        head = np.clip((m.vertices[:, 1] - 0.45 * m.bounds[1, 1]) / (0.2 * m.bounds[1, 1]), 0, 1)[:, None]
        head = head * head * (3 - 2 * head)
        m.vertices = fine.vertices * head + strong.vertices * (1 - head)
    m.export(os.path.join(a.out, "ring.ply"))
    if not smooth:
        np.save(os.path.join(a.out, "normals.npy"), polish_normals(m))

    if stones is None and not a.no_stone:
        top = m.bounds[1, 1]
        prongs = pp._slice_polys(m, top - 0.8)
        if len(prongs) < 3:
            sys.exit("No prongs found to hold a stone. Pass --stones FILE, or --no-stone for a plain band.")
        reach = float(np.mean([np.hypot(x, z) for _, x, z in prongs]))
        cx, cz = np.mean([[x, z] for _, x, z in prongs], axis=0)
        stones = round_brilliant(a.stone_diameter or round(2 * (reach - 0.05), 2))   # girdle in the middle of the prongs
        stones.apply_translation([cx, top + 0.05 - stones.bounds[1, 1], cz])          # table just above the prong tips
    write_info(a.out, m.bounds, list(stones.split()) if stones is not None else [], want)


if __name__ == "__main__":
    main()
