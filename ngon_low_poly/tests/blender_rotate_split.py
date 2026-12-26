"""Run against the saved Edit Mode selection without writing the fixture."""
from pathlib import Path
import sys

import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate
from mathutils import Vector
from ngon_low_poly.geometry.constraints import plane
from ngon_low_poly.geometry.intersections import closest_intersection
from ngon_low_poly.operators.face_rotate_topology import RotationSession

addon.register()
bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
index_mesh(bm)
f = bm.faces.active
sel = [x.index for x in bm.faces if x.select]
assert sel == [17]
original = [plane(bm.faces[i]) for i in (0, 7, 3)]
session = RotationSession(bm, f)
corner = closest_intersection(bm.verts[27].co, original)
distance = Vector(corner).dot(f.normal) - plane(f).offset
contact = session.translate(distance)
assert len(contact[0]) == len(session.verts) - 1
session.show(contact)
assert max(len(v.link_faces) for v in bm.faces.active.verts) == 4
index_mesh(bm)
joined = RotationSession(bm, bm.faces.active)
for angle in (.1, -.1):
    cap = bm.faces.active
    split = joined.generate(plane(cap).rotated((1,0,0), cap.calc_center_median(), angle))
    assert len(split[0]) == len(joined.verts) + 1
    joined.delete(split[0])
session.restore()
index_mesh(bm)
for axis in [(1,0,0), (0,1,0), (0,0,1)]:
    session = RotationSession(bm, f)
    for angle in (.1, -.1):
        target = plane(f).rotated(axis, f.calc_center_median(), angle)
        session.show(session.generate(target))
    session.restore()
pivot = f.calc_center_median()
for angle in (.1, -.2, .2, -.2, .2, -.2):
    assert bpy.ops.mesh.ngon_rotate_topology(
        axis=(1,0,0), angle=angle, pivot=pivot, use_center=False) == {'FINISHED'}
    index_mesh(bm)
    validate(bm, {})
    assert (len(bm.verts), len(bm.faces)) == (31, 23)
    assert len(bm.faces.active.verts) == (4 if angle > 0 else 3)
    assert min(e.calc_length() for e in bm.faces.active.edges) > .01
print("Repeated rim and outgoing edge reversals passed")
bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
index_mesh(bm)
validate(bm, {})
def panel(p):
    return next(g for g in bm.faces if g.normal.dot(Vector(p.normal)) > .999999
                and abs(plane(g).offset-p.offset) < 1e-5)
left, right, opposite = map(panel, original)
shared, = set(left.edges) & set(right.edges)
assert any(v in opposite.verts for v in shared.verts)
assert any(v in bm.faces.active.verts for v in shared.verts)
assert len(bm.faces.active.verts) == 3
print("Rotated through the short rim and preserved the opposite plane")
