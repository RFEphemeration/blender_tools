"""Compare an inset lid tilt and lift through Blender's registered operators."""
from pathlib import Path
import sys
from math import atan
from types import SimpleNamespace as NS
from mathutils import Matrix, Vector
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.operators.edge_grab import EdgeGrab
from ngon_low_poly.geometry.constraints import warped
from ngon_low_poly.geometry.topology import index_mesh
from ngon_low_poly.operators.face_rotate import FaceRotationDrag

addon.register()
ops = bpy.ops.mesh


def count():
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    bm.normal_update()
    assert all(e.is_manifold for e in bm.edges)
    return sum(warped(f) for f in bm.faces)


for planar in (False, True):
    ops.primitive_cube_add()
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_mode(type='FACE')
    ops.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    face = max(bm.faces, key=lambda f: f.normal.z)
    face.select_set(True)
    bm.faces.active = face
    ops.inset(thickness=.25, depth=.25)
    assert count() == 0
    if planar:
        assert ops.ngon_rotate_topology(angle=.12) == {'FINISHED'}
        assert count() == 0
        assert ops.ngon_translate_topology(distance=.08) == {'FINISHED'}
        assert count() == 0
        print("Planar tilt and lift passed without repairs")
    else:
        bpy.ops.transform.rotate(value=.12, orient_axis='X', orient_type='LOCAL')
        print('Native tilt warped', count())
        lid, = [f for f in bm.faces if f.select]
        bpy.ops.transform.translate(value=lid.normal * .08)
        print('Native lift warped', count())
        if count():
            ops.select_all(action='SELECT')
            ops.face_make_planar(repeat=20)
            print('After one repair', count())
    bpy.ops.object.mode_set(mode='OBJECT')

# Sweep a raised inset through a single-corner and a two-corner lock.
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2)
bmesh.ops.bevel(bm, geom=list(bm.edges) + list(bm.verts), offset=.15,
                segments=1, affect='EDGES')
bm.normal_update()
top = max(bm.faces, key=lambda f: f.normal.z)
bmesh.ops.inset_individual(bm, faces=[top], thickness=.18, depth=.07)
index_mesh(bm)
drag = FaceRotationDrag()
drag.bm, drag.face, drag.use_center = bm, top, True
drag.capture_geometry()
for axis in [(1, 0, 0), (1, .01, 0), (1, .3, 0)]:
    drag.axis = axis
    samples = {}
    for px in [*range(85, 131), *range(130, 84, -1)]:
        drag.angle = atan(px / 220)
        drag.resolve_amount()
        if px in samples:
            assert abs(samples[px] - drag.angle) < 1e-5
        elif px > 85:
            assert -1e-5 < drag.angle - samples[px - 1] < .005, (axis, px)
        samples[px] = drag.angle
    assert samples[130] > .41
    drag.restore()

def check_limit(trial, vertex, delta):
    messages = []
    context = NS(area=NS(header_text_set=messages.append),
                 region=NS(type='WINDOW', width=800, height=600),
                 region_data=NS(perspective_matrix=Matrix.Identity(4)),
                 edit_object=bpy.context.edit_object)
    op = EdgeGrab()
    op.adaptive, op.vertex, op.bm = True, vertex, trial
    op.refresh = lambda context: trial.normal_update()
    op.refresh_patch = lambda context, replaced: op.refresh(context)
    before = [(v.co.copy(), v.select) for v in trial.verts]
    for key in ('ESC', 'RET'):
        op.start_patch(context, NS(mouse_x=0, mouse_y=0), 'FREE')
        op.offset = delta
        for v in op.coords:
            v.co += delta
        assert op.modal(context, NS(type='LEFTMOUSE', value='PRESS')) == {'RUNNING_MODAL'}
        op.modal(context, NS(type='MOUSEMOVE', mouse_x=0, mouse_y=0, shift=False))
        assert op.limit_snapshot is not None
        assert 'Planar limit' in messages[-1]
        assert count() == 0
        preview = ([(v.co.copy(), v.select) for v in trial.verts],
                   [tuple(v.index for v in f.verts) for f in trial.faces])
        assert 0 < op.offset.length < delta.length
        assert op.offset.normalized().dot(delta.normalized()) > .99999
        if key == 'ESC':
            accepted = op.offset.copy()
            op.modal(context, NS(type='MOUSEMOVE', mouse_x=1, mouse_y=0, shift=True))
            assert (op.offset - accepted - Vector((.00025, 0, 0))).length < 1e-6
        result = op.modal(context, NS(type=key, value='PRESS'))
        if key == 'ESC':
            assert result == {'CANCELLED'}
            assert [(v.co, v.select) for v in trial.verts] == before
        else:
            assert result == {'FINISHED'} and count() == 0
            assert preview == ([(v.co, v.select) for v in trial.verts],
                               [tuple(v.index for v in f.verts) for f in trial.faces])
        assert op.limit_snapshot is None


# Pull each corner and edge through the inset height. Blender's choice
# of implicit quad diagonal must not change which side can be repaired.
for vertex in (True, False):
    move = ops.ngon_move_vertex_topology if vertex else ops.ngon_move_edge_topology
    items = list(top.verts if vertex else top.edges)
    limit_item = (max(items, key=lambda v: v.co.x) if vertex else
                  max(items, key=lambda e: sum(v.co.x for v in e.verts)))
    pulls = [(item, 'FREE') for item in items]
    if not vertex:
        pulls.extend((item, 'PUSH') for item in items)
    for item, mode in [*pulls, (None, 'FREE')]:
        limit = item is None
        if limit:
            item = limit_item
        data = bpy.data.meshes.new('Inset')
        bm.to_mesh(data)
        obj = bpy.data.objects.new('Inset', data)
        bpy.context.collection.objects.link(obj)
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode='EDIT')
        ops.select_mode(type='VERT' if vertex else 'EDGE')
        ops.select_all(action='DESELECT')
        trial = bmesh.from_edit_mesh(data)
        index_mesh(trial)
        (trial.verts if vertex else trial.edges)[item.index].select_set(True)
        if limit:
            check_limit(trial, vertex, Vector((-3, 0, 0) if vertex else (.22, -.18, .04)))
            bpy.ops.object.mode_set(mode='OBJECT')
            continue
        delta = Vector((.01, .01, -.27))
        expected = [v.co + delta for v in trial.verts if v.select]
        assert len(expected) == (1 if vertex else 2)
        if mode == 'PUSH':
            # A falling ridge becomes a valley. Preserve the bevel and
            # the rest of the box, even if a quad needs its other diagonal.
            fixed = {tuple(v.co) for v in trial.verts if not v.select}
            if item == limit_item:
                # A steeper sideways fold cannot be fitted on this side.
                # Reject it rather than cutting through unrelated bevels.
                bad = Vector((.04, -.08, -.22))
                assert move(grab_mode='PUSH', direction='VIEW', distance=bad.length,
                            offset=bad) == {'CANCELLED'}
                assert len(trial.faces) == len(bm.faces)
                assert fixed == {tuple(v.co) for v in trial.verts if not v.select}
            assert move(grab_mode='PUSH', direction='VIEW', distance=delta.length,
                        offset=delta) == {'FINISHED'}
            assert fixed == {tuple(v.co) for v in trial.verts if not v.select}
            edge, = [e for e in trial.edges if e.select]
            assert edge == trial.select_history.active
        else:
            assert move(grab_mode='FREE', offset=delta) == {'FINISHED'}
        assert len(trial.faces) == len(bm.faces) + (3 if vertex else 2)
        assert count() == 0
        assert all(any(v.select and (v.co-p).length < 1e-6 for v in trial.verts)
                   for p in expected)
        bpy.ops.object.mode_set(mode='OBJECT')
bm.free()
print("Raised inset pivot sweeps, crease reversals and free grabs passed")
# A thin recessed wall at the two-corner lock used to jump back to
# ~.245 radians at .32, .40 and .52 even with an increasing request.
from ngon_low_poly.operators.face_rotate_topology import FaceRotateTopology, RotationSession
class RecessDrag(*FaceRotateTopology.__bases__[:-1]):
    adaptive = True
    generate_preview = FaceRotateTopology.generate_preview

bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2)
bm.normal_update()
top = max(bm.faces, key=lambda f: f.normal.z)
bmesh.ops.inset_individual(bm, faces=[top], thickness=.25, depth=-.25)
index_mesh(bm)
drag = RecessDrag()
drag.bm, drag.face, drag.use_center = bm, top, True
drag.capture_geometry()
drag.session, drag.result = RotationSession(bm, top), None
for drag.axis in ((1,0,0), (1,.3,0)):
    for step in [*range(20,61), *range(60,19,-1)]:
        drag.angle = step / 100
        drag.resolve_amount()
        assert abs(drag.angle - step/100) < 1e-5
        assert all(len(v.link_edges) >= 3 for v in drag.result[0])
from ngon_low_poly.geometry.limits import panel_width
drag.session.delete(drag.result[0])
target = drag.session.planes[top].rotated((1,0,0), top.calc_center_median(), .24)
verts, faces = drag.session.generate(target)
assert min(map(panel_width, faces.values())) < .01
drag.session.delete(verts)
bpy.context.window_manager.ngon_min_width = .025
# Fixed supports stop at the minimum width. Keep the original alternate
# fit covered separately so it remains available for comparison.
from ngon_low_poly.geometry.limits import NarrowPanel
try:
    RotationSession(bm, top).generate(target)
except NarrowPanel:
    pass
else:
    raise AssertionError("Fixed planes accepted a sliver or relaxed supports")
session = RotationSession(bm, top, 'AUTO')
for angle in (.24, .3, .4):
    target = session.planes[top].rotated((1,0,0), top.calc_center_median(), angle)
    verts, faces = session.generate(target)
    assert min(map(panel_width, faces.values())) >= .025
    assert faces[0].normal.dot(Vector(target.normal)) > .99999
    session.delete(verts)
bpy.context.window_manager.ngon_min_width = 0
bm.free()
print("Recessed inset pivot sweeps and sliver prevention passed")
addon.unregister()
