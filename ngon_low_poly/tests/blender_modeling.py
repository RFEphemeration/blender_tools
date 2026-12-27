"""Regression checks for operator gestures and optional read-only modeling files."""
from pathlib import Path
import sys

import bpy
import bmesh
from mathutils import Vector

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
import ngon_low_poly as addon
from ngon_low_poly.geometry.constraints import plane, warped
from ngon_low_poly.geometry.grab import commit_grab
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.operators.face_rotate_topology import RotationSession
from ngon_low_poly.operators.simplify import selected_component

addon.register()
ops = bpy.ops.mesh
bpy.ops.object.mode_set(mode='EDIT')
ops.select_mode(type='VERT')


def mesh():
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    index_mesh(bm)
    return bm


def clear():
    ops.select_all(action='SELECT')
    ops.delete(type='VERT')


for pair in [(0, 3), (2, 4), (1, 4)]:
    clear()
    bm = mesh()
    corners = [bm.verts.new((x,y,0)) for x,y in [(0,0),(3,0),(3,3),(1,1),(0,3)]]
    bm.faces.new(corners)
    for i, v in enumerate(corners):
        v.select = i in pair
    result = ops.ngon_connect()
    if pair == (0, 3):
        assert result == {'FINISHED'} and sorted(len(f.verts) for f in bm.faces) == [3,4]
    else:
        assert result == {'CANCELLED'} and len(bm.faces) == 1
    validate(bm, {})

for mode in ('LAST', 'CENTER'):
    for count in (2, 3):
        clear()
        ops.primitive_cube_add()
        ops.select_all(action='DESELECT')
        bm = mesh()
        vertices = list(bm.faces[0].verts)[:count]
        for v in vertices:
            v.select_set(True)
            bm.select_history.add(v)
        goal = (vertices[-1].co.copy() if mode == 'LAST' else
                sum((v.co for v in vertices), Vector()) / count)
        assert ops.ngon_merge_vertices(destination=mode) == {'FINISHED'}
        assert len(bm.verts) == 9-count
        assert (bm.select_history.active.co-goal).length < 1e-6
        validate(bm, {})

for target in [(1,-1,1), (1,1,1), (1,0,1), (1,1,0)]:
    clear()
    ops.primitive_cube_add()
    ops.select_all(action='DESELECT')
    bm = mesh()
    v = next(v for v in bm.verts if tuple(v.co) == (-1,-1,1))
    v.select_set(True)
    commit_grab(bm, 'PUSH', Vector(target)-v.co, 0, True, vertex=True, weld=True)
    assert tuple(bm.select_history.active.co) == target
    assert all(e.is_manifold for e in bm.edges)
    validate(bm, {})


def available(*names):
    return all((root/'test_geometry'/(name+'.blend')).is_file() for name in names)


def read(name):
    path = root/'test_geometry'/(name+'.blend')
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    return mesh()


rotation = ['rotate split 2 '+suffix for suffix in ('before', 'after', 'after move and rotate')]
if available(*rotation):
    targets = [plane(read(name).faces.active) for name in rotation[1:]]
    bm = read(rotation[0])
    session = RotationSession(bm, bm.faces.active)
    for target, maximum in zip(targets, (31, 26)):
        verts, faces = session.generate(target)
        assert len(faces) <= maximum
        assert all(abs(Vector(target.normal).dot(v.co)-target.offset) < 1e-5 for v in faces[0].verts)
        if maximum == 26:
            assert len(verts) == 42 and len(faces[0].verts) == 6
        session.delete(verts)

if available('test rock'):
    base = read('test rock')
    for depth in (.01, .2, .34, .35, .36, .38, .4, .42, .44):
        bm = base.copy()
        index_mesh(bm)
        session = RotationSession(bm, bm.faces[13])
        session.commit(session.translate, -depth)
        if depth >= .35:
            assert len(bm.faces) > len(base.faces)
        index_mesh(bm)
        session = RotationSession(bm, bm.faces.active)
        session.commit(session.translate, depth)
        assert len(bm.verts) == len(base.verts) and len(bm.faces) == len(base.faces)
        ids = {v: min(base.verts, key=lambda p: (p.co-v.co).length) for v in bm.verts}
        assert all((v.co-p.co).length < 1e-5 for v,p in ids.items())
        assert {frozenset(ids[v] for v in f.verts) for f in bm.faces} == {
            frozenset(f.verts) for f in base.faces}
        validate(bm, {})
        bm.free()

for name in ('make planar', 'merge warp'):
    if not available(name):
        continue
    for mode in ('ACTIVE', 'AVERAGE'):
        bm = read(name)
        old = {v: v.co.copy() for v in bm.verts}
        count = len(bm.faces)
        assert ops.ngon_merge(mode=mode) == {'FINISHED'}
        assert not warped(bm.faces.active)
        assert max((v.co-p).length for v,p in old.items() if v.is_valid) < .15
        if name == 'make planar':
            assert len(bm.faces) == count-1
        else:
            assert len(bm.verts) == len(old)-1

if available('make planar'):
    bm = read('make planar')
    assert ops.ngon_make_planar(preserve=True) == {'CANCELLED'}
    assert ops.ngon_make_planar(preserve=False) == {'FINISHED'}
    assert not any(warped(f) for f in bm.faces if f.select)

if available('constrained rotate and move'):
    bm = read('constrained rotate and move')
    session = RotationSession(bm, bm.faces.active)
    for move, amount in [('G', .005), ('G', -.05), ('R', .05), ('R', -.1), ('G', .1)]:
        if move == 'G':
            verts, panels = session.translate(amount)
        else:
            target = session.supports[0].rotated((0, 1, 0), bm.faces.active.calc_center_median(), amount)
            verts, panels = session.generate(target)
        assert len(verts) > len(session.verts)
        for i, support in enumerate(session.supports[1:], 1):
            n = Vector(support.normal)
            assert panels[i].normal.dot(n) > .99999
            assert all(abs(n.dot(v.co)-support.offset) < 1e-5 for v in panels[i].verts)
        session.delete(verts)

    # Also exercise the no-shelf alternative beyond the first crossing.
    hidden = {v: v.co.copy() for v in bm.verts if v.hide}
    count = len(bm.faces)
    for move, amount in [('G', .1), ('R', .2), ('G', -.05), ('R', -.1)]:
        face = bm.faces.active
        before = plane(face)
        if move == 'G':
            target = before.translated(amount)
            result = ops.ngon_translate_topology(distance=amount, shelves=False)
        else:
            axis = (0, 1, 0)
            target = before.rotated(axis, face.calc_center_median(), amount)
            result = ops.ngon_rotate_topology(axis=axis, angle=amount)
        assert result == {'FINISHED'} and len(bm.faces) == count
        assert [f for f in bm.faces if f.select] == [bm.faces.active]
        # The return slide can split corners while retaining all panels.
        if amount > 0:
            assert len(bm.faces.active.verts) == 6
        assert (bm.faces.active.normal-Vector(target.normal)).length < 1e-5
        # The final reverse tilt can lock onto a corner and shift its pivot.
        if move == 'G' or amount > 0:
            assert all(abs(Vector(target.normal).dot(v.co)-target.offset) < 1e-5
                       for v in bm.faces.active.verts)
        assert all(v.is_valid and v.hide and v.co == p for v, p in hidden.items())
        assert not any(warped(f) for f in bm.faces if not f.hide)
        assert all(e.is_manifold and e.is_contiguous for e in bm.edges if not e.hide)

if available('BirchTree simplification wip'):
    bm = read('BirchTree simplification wip')
    selected = selected_component(bm)
    outside = {tuple(v.co) for v in bm.verts if v not in selected}
    for v in bm.verts:
        if v not in selected:
            v.hide_set(True)
    assert ops.ngon_simplify(vertices_mode='RATIO', vertices_ratio=.5) == {'FINISHED'}
    assert outside == {tuple(v.co) for v in bm.verts if v.hide}
    assert sum(not v.hide for v in bm.verts) == 88
addon.unregister()
print('Modeling checks passed')
