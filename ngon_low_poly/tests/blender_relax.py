"""Planarization regressions using Blender subdivision and randomized vertices."""
from pathlib import Path
import sys
from time import perf_counter

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.constraints import warped
from ngon_low_poly.geometry.relax import relax_planes
from ngon_low_poly.geometry.topology import index_mesh, validate

addon.register()
ops = bpy.ops.mesh
for cuts, seed in [(4, 2), (10, 2), (5, 7)]:
    ops.primitive_cube_add()
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_all(action='SELECT')
    ops.subdivide(number_cuts=cuts)
    bpy.ops.transform.vertex_random(offset=.025, seed=seed)
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    index_mesh(bm)
    assert any(warped(f) for f in bm.faces)
    before = [v.co.copy() for v in bm.verts]
    normals = {f: f.normal.copy() for f in bm.faces}
    start = perf_counter()
    assert ops.ngon_make_planar() == {'FINISHED'}
    elapsed = perf_counter() - start
    index_mesh(bm)
    validate(bm, normals)
    assert len(bm.faces) == 6 * (cuts+1)**2
    assert len(bm.verts) == len(before)
    assert max((p-v.co).length for p,v in zip(before, bm.verts)) < .1
    print(len(bm.faces), "panels flattened in", round(elapsed, 3), "seconds")
    bpy.ops.object.mode_set(mode='OBJECT')

# A mixed quad and pentagon must keep the pinned corners bit-for-bit.
bm = bmesh.new()
verts = [bm.verts.new(p) for p in [(0,0,0), (1,0,0), (1,1,.1), (0,1,0),
                                  (2,0,0), (2,1,0), (1.5,1.25,.2)]]
bm.faces.new(verts[:4])
bm.faces.new([verts[i] for i in (1,4,5,6,2)])
index_mesh(bm)
pinned = {v: v.co.copy() for v in verts[:2]}
relax_planes(bm, [0,1], True, pinned=pinned)
validate(bm, {})
assert all(v.co == point for v, point in pinned.items())
bm.free()
addon.unregister()
