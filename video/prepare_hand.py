#!/usr/bin/env python3
"""Cuts the hand out of Blender Studio's sculpted woman (Human Base Meshes, CC0) and saves what hand.py needs to pose it.

    python video/prepare_hand.py human_base_meshes_bundle.blend video/assets/hand.npz
The bundle: https://download.blender.org/demo/asset-bundles/human-base-meshes/   (only needed to make the file again)"""
import sys

import bpy
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra

FINGERS = {"thumb": (353.8, -142.0, 789.4), "index": (408.3, -134.1, 721.8), "middle": (418.2, -104.8, 698.1),
           "ring": (411.2, -73.0, 695.6), "little": (404.0, -27.8, 706.5)}       # fingertips in the sculpture, mm


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    with bpy.data.libraries.load(sys.argv[1]) as (_, t):
        t.objects = ["GEO-body_female_realistic"]
    o = t.objects[0]
    bpy.context.collection.objects.link(o)
    o.modifiers[0].levels = o.modifiers[0].total_levels
    me = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    v = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", v)
    v = v.reshape(-1, 3) * 1000
    q = np.empty(len(me.loops), int)
    me.loops.foreach_get("vertex_index", q)
    q = q.reshape(-1, 4)

    def part(v, q, keep):
        used, inv = np.unique(q[keep], return_inverse=True)
        return v[used], inv.reshape(-1, 4)

    axis = np.array([0.36, -0.16, -0.92])                            # wrist to fingertips
    axis /= np.linalg.norm(axis)
    tip = np.array(FINGERS["middle"])
    v, q = part(v, q, ((v[:, 0] > 200) & ((v - tip) @ axis > -330))[q].all(1))
    e = np.r_[q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 3]], q[:, [3, 0]], q[:, [0, 2]], q[:, [1, 3]]]
    graph = lambda v, e: coo_matrix((np.linalg.norm(v[e[:, 0]] - v[e[:, 1]], axis=1), (e[:, 0], e[:, 1])), (len(v), len(v))).tocsr()
    _, label = connected_components(graph(v, e), False)
    v, q = part(v, q, label[q[:, 0]] == label[np.argmin(np.linalg.norm(v - tip, axis=1))])
    e = np.unique(np.sort(np.r_[q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 3]], q[:, [3, 0]], q[:, [0, 2]], q[:, [1, 3]]], 1), axis=0)
    seeds = [int(np.argmin(np.linalg.norm(v - np.array(p), axis=1))) for p in FINGERS.values()]
    walk = dijkstra(graph(v, e), False, seeds)
    print(len(v), "vertices", v.min(0).round(), v.max(0).round(), "seeds off by", [round(float(np.linalg.norm(v[s] - np.array(p))), 2) for s, p in zip(seeds, FINGERS.values())])
    np.savez_compressed(sys.argv[2], v=v.astype(np.float32), q=q.astype(np.int32), walk=walk.astype(np.float32))


if __name__ == "__main__":
    main()
