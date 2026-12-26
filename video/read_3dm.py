"""Rhino / Matrix / RhinoGold files (.3dm): the visible metal with its exact normals, and the stones."""
import numpy as np
import rhino3dm as r3
import trimesh


def _arrays(mesh):
    v = np.array([[p.X, p.Y, p.Z] for p in mesh.Vertices])
    n = np.array([[p.X, p.Y, p.Z] for p in mesh.Normals]) if len(mesh.Normals) else np.zeros_like(v)
    f = []
    for a, b, c, d in (mesh.Faces[i] for i in range(len(mesh.Faces))):
        f.append((a, b, c))
        if d != c:
            f.append((a, c, d))
    return v, n, np.array(f, int).reshape(-1, 3)


def _meshes(geo):
    """Rhino stores the display mesh of every face; reading it avoids re-tessellating the surfaces."""
    if isinstance(geo, r3.Mesh):
        return [_arrays(geo)]
    if isinstance(geo, r3.Extrusion):
        geo = geo.ToBrep(False)
    if not isinstance(geo, r3.Brep):
        return []
    found = [geo.Faces[i].GetMesh(r3.MeshType.Any) for i in range(len(geo.Faces))]
    return [_arrays(m) for m in found if m is not None and len(m.Faces)]


def _join(parts):
    k = np.cumsum([0] + [len(p[0]) for p in parts])
    return (np.vstack([p[0] for p in parts]), np.vstack([p[1] for p in parts]),
            np.vstack([p[2] + o for p, o in zip(parts, k)]))


def _matrix(x):
    return np.array([[getattr(x, "M%d%d" % (i, j)) for j in range(4)] for i in range(4)])


def load(path):
    """-> metal vertices, metal normals, metal faces, [stones as closed trimeshes]; file units turned into mm."""
    doc = r3.File3dm.Read(path)
    if doc is None:
        raise SystemExit("Cannot read %s as a Rhino file" % path)
    mm = {"Millimeters": 1, "Centimeters": 10, "Meters": 1000, "Inches": 25.4}.get(str(doc.Settings.ModelUnitSystem).split(".")[-1], 1)
    objects = list(doc.Objects)
    by_id = {str(o.Attributes.ObjectId): o for o in objects}
    blocks = {str(b.Id): [str(i) for i in b.GetObjectIds()] for b in doc.InstanceDefinitions}
    is_gem = lambda *names: any(w in (n or "").lower() for n in names for w in ("gem", "diamond", "stone", "brilliant"))

    metal, stones, skipped = [], [], 0
    for o in objects:
        a = o.Attributes
        layer = doc.Layers[a.LayerIndex]
        if a.IsInstanceDefinitionObject or not a.Visible or not layer.IsVisible:
            skipped += 1
            continue
        if type(o.Geometry).__name__.startswith("InstanceRef"):
            x = _matrix(o.Geometry.Xform)
            for ref in blocks.get(str(o.Geometry.ParentIdefId), []):
                src = by_id[ref]
                parts = _meshes(src.Geometry)
                if not parts:
                    continue
                v, n, f = _join(parts)
                v = trimesh.transform_points(v, x)
                if is_gem(layer.Name, src.Attributes.Name, doc.Layers[src.Attributes.LayerIndex].Name):
                    stones.append((v, f))
                else:
                    n = n @ np.linalg.inv(x[:3, :3])
                    metal.append((v, n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None], f))
            continue
        parts = _meshes(o.Geometry)
        if not parts:
            continue
        if is_gem(layer.Name, a.Name):
            v, _, f = _join(parts)
            stones.append((v, f))
        else:
            metal += parts
    closed = []
    for v, f in stones:
        s = trimesh.Trimesh(v * mm, f, process=False)
        s.merge_vertices(digits_vertex=4)
        s.update_faces(s.nondegenerate_faces())
        s.remove_unreferenced_vertices()
        if not s.is_watertight:                                     # refraction needs a closed stone; cut stones are convex
            s = s.convex_hull
        s.fix_normals()
        closed.append(s)
    if not metal:
        raise SystemExit("No visible metal in %s" % path)
    v, n, f = _join(metal)
    print("Rhino file: %d metal faces, %d stones (%d hidden or helper objects ignored)" % (len(metal), len(closed), skipped))
    return v * mm, n, f, closed
