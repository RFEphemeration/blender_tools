"""Alternate actual registered operators on face rotate.blend in memory."""
from pathlib import Path
import sys
import bpy
import bmesh
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.constraints import plane, warped
from ngon_low_poly.geometry.topology import index_mesh
from ngon_low_poly.geometry.transfer import replace_mesh
from ngon_low_poly.operators.face_rotate_topology import RotationSession

addon.register()
data = bpy.context.edit_object.data
bm = bmesh.from_edit_mesh(data)
index_mesh(bm)
original = bm.copy()
ops = bpy.ops.mesh


def reset(snapshot, index=None):
    replace_mesh(bm, snapshot)
    if index is not None:
        for face in bm.faces:
            face.select_set(False)
        bm.faces.active = bm.faces[index]
        bm.faces.active.select_set(True)
    bmesh.update_edit_mesh(data)


def edit(rotate, amount, adaptive=True):
    face = bm.faces.active
    before = plane(face)
    if adaptive:
        # These historical sequences require relaxing four warped supports.
        # Exercise the retired solver directly, never as an operator fallback.
        reference = RotationSession(bm, face, 'AUTO')
    if rotate:
        axis = (1,1,1)
        expected = before.rotated(axis, face.calc_center_median(), amount)
        command = ops.ngon_rotate_topology if adaptive else ops.ngon_rotate
        if adaptive:
            reference.commit(reference.generate, expected)
        else:
            result = command(axis=axis, angle=amount)
    else:
        expected = before.translated(amount)
        command = ops.ngon_translate_topology if adaptive else ops.ngon_translate
        if adaptive:
            reference.commit(reference.translate, amount)
        else:
            result = command(distance=amount)
    if not adaptive:
        assert result == {'FINISHED'}, (rotate, amount, adaptive)
    index_mesh(bm)
    face = bm.faces.active
    assert [f for f in bm.faces if f.select] == [face]
    n = Vector(expected.normal)
    assert face.normal.dot(n) > .999999 and not warped(face)
    assert all(abs(n.dot(v.co)-expected.offset) < 1e-5 for v in face.verts)
    assert all(e.is_manifold and e.is_contiguous for e in bm.edges)


# The four warped neighbors are preferences. Exercise live operators,
# including a second invocation using the committed result.
for rotate in (False, True):
    for sign in (-1,1):
        reset(original)
        for turn in (rotate, not rotate):
            f = bm.faces.active
            support = plane(f)
            amount = sign*.01
            if turn:
                target = support.rotated((0,1,0),f.calc_center_median(),amount)
                result = ops.ngon_rotate_topology(axis=(0,1,0), angle=amount)
            else:
                target = support.translated(amount)
                result = ops.ngon_translate_topology(distance=amount)
            assert result == {'FINISHED'}, (turn,sign)
            f = bm.faces.active
            assert not warped(f) and f.select
            assert all(abs(Vector(target.normal).dot(v.co)-target.offset)<1e-5 for v in f.verts)
            assert all(e.is_manifold and e.is_contiguous for e in bm.edges)

for adaptive in (False, True):
    for first in (0,1):
        reset(original)
        for i in range(6):
            edit((first+i)%2, .01 if i%4 < 2 else -.01, adaptive)
        if adaptive:
            active = bm.faces.active
            neighbors = [f.index for e in active.edges for f in e.link_faces if f != active]
            snapshot = bm.copy()
            for neighbor in neighbors:
                for sign in (-1,1):
                    reset(snapshot, neighbor)
                    edit(first, sign*.01)
                    edit(1-first, sign*.01)
            snapshot.free()

for rotated in (False, True):
    reset(original)
    if rotated:
        edit(True, .04)
    snapshot = bm.copy()
    for i in range(len(snapshot.faces)):
        for amount in (-.01,.01):
            reset(snapshot, i)
            edit(False, amount)
    print('Translated both ways on',len(snapshot.faces),'faces')
    snapshot.free()
original.free()
addon.unregister()
