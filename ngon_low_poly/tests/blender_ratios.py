"""Compare angular grouping with the reference and ratio vs count results."""
from pathlib import Path
import sys
import math
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.planes import dot, unit
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.simplification.normal_clustering import clusters, direction_count

addon.register()


def reference(faces, angle):
    result = []
    for face in sorted(faces, key=lambda f: -f.calc_area()):
        n = unit(face.normal)
        for axis, ids in result:
            if dot(axis, n) >= math.cos(angle):
                ids.append(face.index)
                break
        else:
            result.append((n, [face.index]))
    return [ids for axis, ids in result]


def run(**settings):
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    index_mesh(bm)
    for angle in (.00001, .1, .4, .7):
        ids = reference(bm.faces, angle)
        assert ids == [[f.index for f in faces] for n, faces in clusters(bm.faces, angle)]
        assert len(ids) == direction_count(bm.faces, angle)
    assert bpy.ops.mesh.ngon_simplify(**settings) == {'FINISHED'}
    index_mesh(bm)
    validate(bm,{})
    counts = len(bm.verts), len(bm.faces), direction_count(bm.faces, .001)
    bpy.ops.object.mode_set(mode='OBJECT')
    return counts


absolute = run(vertices=21, faces=40, directions=40, steps=2)
relative = run(vertices_mode='RATIO', vertices_ratio=.5, faces_mode='RATIO', faces_ratio=.5,
               directions_mode='RATIO', directions_ratio=.5, steps_mode='RATIO', steps_ratio=.05)
mixed = run(vertices=21, faces_mode='RATIO', faces_ratio=.5, directions=40, steps=2)
assert absolute == relative == mixed and absolute[0] < 42
assert run(vertices_mode='RATIO', vertices_ratio=1, faces_mode='RATIO', faces_ratio=1,
           directions_mode='RATIO', directions_ratio=1) == (42,80,80)
assert run(vertices=21, directions=80, steps=16, batch_size=8)[0] == 26
assert run(vertices=21, directions=80, steps=2, batch_size=1)[0] == 40
assert run(vertices=21, directions=80, steps=0)[0] == 21

# Keep explicit seam endpoints on an otherwise reducible model.
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3)
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
index_mesh(bm)
bm.edges[0].seam = True
ends = {tuple(v.co) for v in bm.edges[0].verts}
assert bpy.ops.mesh.ngon_simplify(vertices=81, directions=320, steps=81) == {'FINISHED'}
assert len(bm.verts) == 81
assert any(e.seam and {tuple(v.co) for v in e.verts} == ends for e in bm.edges)
validate(bm, {})
print('Count and ratio tests passed', absolute)
addon.unregister()
