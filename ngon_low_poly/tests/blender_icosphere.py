"""Rotate a triangular facet without opening remote high-valence corners."""
from pathlib import Path
import sys

import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.constraints import plane
from ngon_low_poly.geometry.planes import dot
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.operators.face_rotate_topology import RotationSession

addon.register()
ops = bpy.ops.mesh
ops.primitive_ico_sphere_add(subdivisions=3)
bpy.ops.object.mode_set(mode='EDIT')
ops.select_mode(type='FACE')
ops.select_all(action='DESELECT')
bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
index_mesh(bm)
face = bm.faces[0]
face.select_set(True)
bm.faces.active = face
session = RotationSession(bm, face)
assert session.convex
assert max(abs(dot(n, v.co)-d) for f, (n,d) in session.planes.items() for v in f.verts) < 1e-12
remote = [v.co.copy() for v in bm.verts if v not in face.verts]
for angle in (.01, .02, .03, .04, .05, .06, -.04):
    target = plane(face).rotated((1,0,0), face.calc_center_median(), angle)
    session.show(session.generate(target))
    assert bm.faces.active.select
session.restore()
assert ops.ngon_rotate_topology(angle=.02, axis=(1,0,0)) == {'FINISHED'}
index_mesh(bm)
validate(bm, {})
assert all(e.is_manifold for e in bm.edges)
assert all(any((p-v.co).length < 1e-6 for v in bm.verts) for p in remote)
print("Icosphere high-valence rotation passed")
addon.unregister()
