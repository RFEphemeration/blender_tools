"""Time the public operator from 1,500 vertices to 750 in Edit Mode."""
from pathlib import Path
import sys
from math import sin, cos
from time import perf_counter
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.simplification.normal_clustering import direction_count

addon.register()
ops = bpy.ops.mesh
for shape in ('sphere', 'torus', 'quad sphere', 'quad torus', 'randomized sphere', 'sculpt'):
    if shape == 'sculpt':
        ops.primitive_ico_sphere_add(subdivisions=5)
        for v in bpy.context.object.data.vertices:
            x,y,z = v.co
            width = 1 + .2*sin(5*z) + .09*cos(7*x)*cos(6*y)
            v.co = (x*width + .15*sin(3*z), y*width, 1.5*z)
    elif 'sphere' in shape:
        ops.primitive_uv_sphere_add(segments=107, ring_count=15)
    else:
        ops.primitive_torus_add(major_segments=50, minor_segments=30)
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_all(action='SELECT')
    if shape == 'sculpt':
        ops.decimate(ratio=2996.5/5120)
    if not shape.startswith('quad'):
        ops.quads_convert_to_tris()
    if shape.startswith('randomized'):
        bpy.ops.transform.vertex_random(offset=.012, seed=17)
    data = bpy.context.edit_object.data
    bm = bmesh.from_edit_mesh(data)
    index_mesh(bm)
    assert len(bm.verts) == 1500
    characteristic = len(bm.verts)-len(bm.edges)+len(bm.faces)
    directions = direction_count(bm.faces, .00174533)
    start = perf_counter()
    result = ops.ngon_simplify(vertices_mode='RATIO', vertices_ratio=.5)
    duration = perf_counter() - start
    index_mesh(bm)
    print(shape, result, round(duration,3),len(bm.verts),len(bm.faces), 'starting normals', directions,flush=True)
    validate(bm, {})
    assert all(e.is_manifold for e in bm.edges)
    assert len(bm.verts)-len(bm.edges)+len(bm.faces) == characteristic
    assert len(bm.verts) == 750
    bpy.ops.object.mode_set(mode='OBJECT')
addon.unregister()
