"""Exercise native editing sequences followed by a planar reduction."""
import sys
from pathlib import Path
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate

addon.register()
ops = bpy.ops.mesh
for seed in range(10):
    ops.primitive_cube_add()
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_all(action='SELECT')
    ops.subdivide(number_cuts=1)
    bpy.ops.transform.vertex_random(offset=.035, seed=seed)
    case = seed % 5
    if case == 1:
        ops.face_make_planar(repeat=8)
    if case >= 2:
        ops.quads_convert_to_tris()
    if case == 3:
        ops.decimate(ratio=.82)
    if case == 4:
        ops.dissolve_limited(angle_limit=.05)
    data = bpy.context.edit_object.data
    bm = bmesh.from_edit_mesh(data)
    index_mesh(bm)
    start = len(bm.verts)
    result = ops.ngon_simplify(vertices=start-2, directions=100, steps=2, preservation=0)
    index_mesh(bm)
    print('seed', seed, result, start, len(bm.verts), len(bm.faces))
    assert result == {'FINISHED'}
    validate(bm, {})
    assert bm.loops.layers.uv.active is not None
    assert len(bm.verts) < start and all(e.is_manifold for e in bm.edges)
    assert len(bm.verts)-len(bm.edges)+len(bm.faces) == 2
    bpy.ops.object.mode_set(mode='OBJECT')
addon.unregister()
