"""Rotate a triangular facet without opening remote high-valence corners."""
from pathlib import Path
from types import SimpleNamespace as NS
from math import dist
import sys

import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry import solid
from ngon_low_poly.geometry.constraints import plane
from ngon_low_poly.geometry.planes import dot
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.operators.face_rotate_topology import FaceTranslateTopology, RotationSession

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
# Typed distance and vertical mouse motion must not rebuild an identical
# island. Clearing the number returns to the accumulated horizontal drag.
ctx = NS(edit_object=bpy.context.edit_object,
         area=NS(header_text_set=lambda text: None, tag_redraw=lambda: None))
cls = FaceTranslateTopology
tool = type('Tool', cls.__bases__[:-1],
            {k: v for k, v in vars(cls).items() if not k.startswith('_')})()
assert tool.start_plane_drag(ctx, NS(mouse_x=0)) == {'RUNNING_MODAL'}


def send(key, x=0):
    return tool.modal(ctx, NS(type=key, mouse_x=x, value='PRESS', shift=False, ctrl=False))


for key in ('PERIOD', 'ZERO', 'ZERO', 'ONE'):
    send(key)
cap = bm.faces.active
for x in range(1, 101):
    send('MOUSEMOVE', x)
assert cap.is_valid and bm.faces.active == cap and abs(tool.distance - .001) < 1e-6
send('LEFT_CTRL')
assert not tool.snapped
for _ in range(4):
    send('BACK_SPACE')
assert not tool.number_text and tool.distance > .001
cap = bm.faces.active
send('MOUSEMOVE', 100)
assert cap.is_valid and bm.faces.active == cap
# Once a convex cap is beyond all fixed supports, further overshoot
# cannot expose more geometry. Ctrl and backtracking still re-evaluate.
send('MOUSEMOVE', 600)
assert tool.limited and 0 < tool.distance <= tool.outward
boundary = tool.distance
send('ZERO', 600)
assert not tool.limited
send('BACK_SPACE', 600)
assert tool.limited and tool.showing_limit and tool.distance == boundary
cap = bm.faces.active
for x in (650, 850, 720):
    send('MOUSEMOVE', x)
    assert tool.distance == boundary and cap.is_valid and bm.faces.active == cap
send('MOUSEMOVE', 1)
assert not tool.limited and not tool.showing_limit and tool.distance < boundary
send('MOUSEMOVE', 640)
assert tool.showing_limit
send('MOUSEMOVE', -4000)
assert tool.limited and tool.inward < tool.distance < 0
cap = bm.faces.active
send('MOUSEMOVE', -5000)
assert cap.is_valid and cap == bm.faces.active
send('MOUSEMOVE', 640)
assert tool.distance == boundary and tool.showing_limit > 0
send('LEFT_CTRL', 640)
assert not tool.showing_limit
assert send('ESC') == {'CANCELLED'}
index_mesh(bm)
assert len(bm.faces) == 320 and face.select and bm.faces.active == face
session = RotationSession(bm, face)
assert session.convex
assert max(abs(dot(n, v.co)-d) for f, (n,d) in session.planes.items() for v in f.verts) < 1e-12
# Compare the bounded batch implementation against the scalar reference
# including face source keys and winding, not just the final vertex count.
targets = [plane(face).rotated((1,0,0), face.calc_center_median(), a)
           for a in (.01, -.04, .06)]
threshold = solid.BATCH_THRESHOLD
try:
    solid.BATCH_THRESHOLD = 10**9
    reference = RotationSession(bm, face)
    expected = [reference.solid.cut(t) for t in targets]
finally:
    solid.BATCH_THRESHOLD = threshold
for target, (coords, rings) in zip(targets, expected):
    points, loops = session.solid.cut(target)
    assert loops == rings and len(coords) == len(points)
    assert max(dist(p,q) for p,q in zip(points, coords)) < 1e-10
remote = [v.co.copy() for v in bm.verts if v not in face.verts]
for angle in (.01, .02, .03, .04, .05, .06, -.04):
    target = plane(face).rotated((1,0,0), face.calc_center_median(), angle)
    session.show(session.generate(target))
    assert bm.faces.active.select and bm.select_history.active is None
session.restore()
assert bm.select_history.active is None
assert ops.ngon_rotate_topology(angle=.02, axis=(1,0,0)) == {'FINISHED'}
index_mesh(bm)
validate(bm, {})
assert bm.select_history.active == bm.faces.active and bm.faces.active.select
assert all(e.is_manifold for e in bm.edges)
assert all(any((p-v.co).length < 1e-6 for v in bm.verts) for p in remote)
print("Icosphere high-valence rotation passed")
addon.unregister()
