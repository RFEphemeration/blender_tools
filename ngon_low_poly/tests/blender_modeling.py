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


# A warped quad has the same oriented area for either diagonal.
from ngon_low_poly.geometry.constraints import panel_fit
quad = [Vector(p) for p in ((0,0,0),(2,0,0),(2,1,.2),(0,1,0))]
fit_panel = panel_fit(quad)
for i in (0,1):
    a,b,c,d = quad[i:]+quad[:i]
    area = ((b-a).cross(c-a)+(c-a).cross(d-a))*.5
    assert (area-Vector(fit_panel.plane.normal)*fit_panel.area).length < 1e-6
assert abs(Vector(fit_panel.plane.normal).dot(sum(quad, Vector())/4)-fit_panel.plane.offset)<1e-6
assert 0 < fit_panel.confidence < panel_fit([(x,y,z*.1) for x,y,z in quad]).confidence < 1
try:
    panel_fit([(0,0,0),(1,1,0),(0,1,0),(1,0,0)])
    raise AssertionError("Opposing area vectors cannot define a target")
except ValueError:
    pass

ops.select_mode(type='FACE')
for op in ('ngon_merge','ngon_translate_topology','ngon_rotate_topology','ngon_translate','ngon_rotate'):
    for count in (1,2):
        clear()
        bm = mesh()
        vs = [bm.verts.new(p) for p in ((0,0,0),(1,0,0),(2,0,0),(0,1,.1),(1,1,0),(2,1,.05))]
        a = bm.faces.new((vs[0],vs[1],vs[4],vs[3]))
        b = bm.faces.new((vs[1],vs[2],vs[5],vs[4]))
        index_mesh(bm)
        assert warped(a) and warped(b)
        bm.faces.active = a
        a.select_set(True)
        if count == 2 or op == 'ngon_merge':
            b.select_set(True)
        target = plane(a)
        if op == 'ngon_merge':
            args = {'mode':'ACTIVE' if count == 1 else 'AVERAGE'}
            if count == 2:
                from ngon_low_poly.geometry.planes import Plane
                target = Plane.through(panel_fit(vs[i].co for i in (0,1,2,5,4,3)).plane.normal, vs[1].co)
        elif 'translate' in op:
            args = {'distance':.02}
            target = target.translated(.02)
        else:
            pivot = a.calc_center_median() if count==1 else sum((v.co for v in vs), Vector())/6
            args = {'angle':.02, 'axis':(1,0,0)}
            target = target.rotated((1,0,0), pivot, .02)
        assert getattr(ops,op)(**args) == {'FINISHED'}, (op,count)
        result = bm.faces.active
        assert len(bm.faces) == (1 if op == 'ngon_merge' else 2)
        assert all(not warped(f) for f in bm.faces if f.select)
        assert all(abs(Vector(target.normal).dot(v.co)-target.offset)<1e-5 for v in result.verts), (op,count)
# A warped panel at the far end of one connected strip must not be refitted.
for rotate in (False, True):
    clear()
    bm = mesh()
    rows = [[bm.verts.new((x,y,.15 if x==5 and y else 0)) for y in range(2)] for x in range(6)]
    strip = [bm.faces.new([a[0],b[0],b[1],a[1]]) for a,b in zip(rows,rows[1:])]
    index_mesh(bm)
    bm.faces.active = strip[0]
    strip[0].select_set(True)
    original = {tuple(v.co) for v in strip[-1].verts}
    assert warped(strip[-1])
    # Tilt a non-coplanar end around its fixed seam.
    for v in rows[0]:
        v.co.z += .4
    bm.normal_update()
    if rotate:
        assert ops.ngon_rotate_topology(axis=(0,1,0),angle=.01) == {'FINISHED'}
    else:
        assert ops.ngon_translate_topology(distance=.01) == {'FINISHED'}
    assert any({tuple(v.co) for v in f.verts} == original and warped(f) for f in bm.faces)

ops.select_mode(type='VERT')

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
    session = RotationSession(bm, bm.faces.active, 'AUTO')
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
        session = RotationSession(bm, bm.faces[13], 'AUTO')
        session.commit(session.translate, -depth)
        if depth >= .35:
            assert len(bm.faces) > len(base.faces)
        index_mesh(bm)
        session = RotationSession(bm, bm.faces.active, 'AUTO')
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

if available('face translate limit'):
    bm = read('face translate limit')
    session = RotationSession(bm, bm.faces.active)
    for distance in (-.055, -.07, -.08, .033, .035, .037, .04):
        verts, panels = session.translate(distance)
        split = distance in (.033, .035)
        assert len(panels) == len(session.faces) + int(split)
        assert ((0, 1) in panels) == split
        if distance > 0:
            assert len(panels[0].verts) == 3
        for key, panel in panels.items():
            source = key[0] if isinstance(key, tuple) else key
            support = session.supports[source]
            offset = support.offset + (distance if source == 0 else 0.)
            assert all(abs(Vector(support.normal).dot(v.co)-offset) < 1e-5 for v in panel.verts)
        session.delete(verts)
    assert ops.ngon_translate_topology(distance=.034) == {'FINISHED'}
    assert sum(f.select for f in bm.faces) == 2
    bm = read('face translate limit')
    assert ops.ngon_translate_topology(distance=-.08) == {'FINISHED'}
    assert all(e.is_manifold for e in bm.edges if e.select)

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
            result = ops.ngon_translate_topology(distance=amount)
        else:
            axis = (0, 1, 0)
            target = before.rotated(axis, face.calc_center_median(), amount)
            result = ops.ngon_rotate_topology(axis=axis, angle=amount)
        assert result == {'FINISHED'} and len(bm.faces) == count
        assert [f for f in bm.faces if f.select] == [bm.faces.active]
        # The return slide can split corners while retaining all panels.
        if move == 'G' and amount > 0:
            # Fixed supports lose a rim edge at the second contact.
            assert len(bm.faces.active.verts) == 5
        assert (bm.faces.active.normal-Vector(target.normal)).length < 1e-5
        # The final reverse tilt can lock onto a corner and shift its pivot.
        if move == 'G' or amount > 0:
            assert all(abs(Vector(target.normal).dot(v.co)-target.offset) < 1e-5
                       for v in bm.faces.active.verts)
        assert all(v.is_valid and v.hide and v.co == p for v, p in hidden.items())
        assert not any(warped(f) for f in bm.faces if not f.hide)
        assert all(e.is_manifold and e.is_contiguous for e in bm.edges if not e.hide)

if available('translate shelf extrusion'):
    bm = read('translate shelf extrusion')
    face = bm.faces.active
    # The saved file is the old result. Retract the eight straight walls
    # in memory, then repeat that exact pull using the current solver.
    v = face.verts[0]
    edge, = [e for e in v.link_edges if e not in face.edges]
    height = (v.co-edge.other_vert(v).co).dot(face.normal)
    assert ops.ngon_translate_topology(distance=-height) == {'FINISHED'}
    index_mesh(bm)
    session = RotationSession(bm, bm.faces.active, 'AUTO')
    original = [v.co.copy() for v in session.verts]
    count = len(bm.faces)
    for distance, maximum in ((.005, 0), (.03, 3), (height, 4)):
        verts, panels = session.translate(distance)
        assert len(panels) <= len(session.faces) + maximum
        for i, support in enumerate(session.supports[1:], 1):
            n = Vector(support.normal)
            assert panels[i].normal.dot(n) > .99999
            assert all(abs(n.dot(v.co)-support.offset) < 1e-5 for v in panels[i].verts)
        session.delete(verts)
    assert ops.ngon_translate_topology(distance=height) == {'FINISHED'}
    assert len(bm.faces) <= count + 4
    assert ops.ngon_translate_topology(distance=-height) == {'FINISHED'}
    assert len(bm.faces) == count
    restored = RotationSession(bm, bm.faces.active)
    assert len(restored.verts) == len(original)
    assert all(min((v.co-p).length for v in restored.verts) < 1e-5 for p in original)

expected_area = None
if available('push full cutoff extrude expected'):
    reference = read('push full cutoff extrude expected').faces.active
    expected_area = reference.calc_area()
    expected_center = reference.calc_center_median().copy()
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    count = len(bm.faces)
    corners = [v.co.copy() for v in RotationSession(bm, reference).verts if len(v.link_edges)>2]
    assert ops.ngon_translate_topology(distance=-.06) == {'FINISHED'}
    assert len(bm.faces) == count
    assert ops.ngon_translate_topology(distance=.06) == {'FINISHED'}
    assert len(bm.faces) == count
    assert all(min((p-v.co).length for v in bm.verts if not v.hide)<1e-5 for p in corners)
    assert abs(bm.faces.active.calc_area()-expected_area) < 1e-6

for name in ('push full cutoff', 'push full cutoff shelves', 'push full cutoff shelves 2'):
    if not available(name):
        continue
    bm = read(name)
    # The second and third files highlight suspicious sides of the same cap.
    direction = Vector((-.9725, -.0167, .2323))
    face = max((f for f in bm.faces if f.normal.dot(direction) > .99999),
               key=lambda f: f.calc_area())
    walls = [g for e in face.edges for g in e.link_faces
             if len(g.verts) == 4 and abs(g.normal.dot(face.normal)) < .03]
    assert len(walls) == 5 and any(g.select for g in [face, *walls])
    height = sum((face.verts[0].co-v.co).dot(face.normal) for g in walls
                 for v in g.verts if v not in face.verts) / (2*len(walls))
    if name == 'push full cutoff':
        session = RotationSession(bm, face)
        for depth in (.07, .0731, .0732, .075, .1, .15, .2):
            verts, panels = session.translate(-depth)
            assert .015 < panels[0].calc_area() < .05
            assert len(panels) >= len(session.faces)-len(walls)
            session.delete(verts)
    ops.select_all(action='DESELECT')
    face.select_set(True)
    bm.faces.active = face
    assert ops.ngon_translate_topology(distance=-height) == {'FINISHED'}
    index_mesh(bm)
    session = RotationSession(bm, bm.faces.active, 'AUTO')
    original = [v.co.copy() for v in session.verts]
    verts, panels = session.translate(height)
    assert len(panels) == len(session.faces) + int(name == 'push full cutoff')
    for i, support in enumerate(session.supports[1:], 1):
        n = Vector(support.normal)
        assert panels[i].normal.dot(n) > .99999
        assert all(abs(n.dot(v.co)-support.offset) < 1e-5 for v in panels[i].verts)
    session.delete(verts)
    if name == 'push full cutoff':
        # Keep the former shelf method covered as an offline reference.
        assert ops.ngon_translate_topology(distance=height) == {'CANCELLED'}
        session.commit(session.translate, height)
        index_mesh(bm)
    else:
        assert ops.ngon_translate_topology(distance=height) == {'FINISHED'}
    assert ops.ngon_translate_topology(distance=-height) == {'FINISHED'}
    restored = RotationSession(bm, bm.faces.active)
    assert len(restored.verts) == len(original)
    assert all(min((v.co-p).length for v in restored.verts) < 2e-5 for p in original)
    if name == 'push full cutoff':
        if expected_area:
            offset = (expected_center-bm.faces.active.verts[0].co).dot(bm.faces.active.normal)
            verts, panels = restored.translate(offset)
            assert len(panels) == len(restored.faces)
            assert abs(panels[0].calc_area()-expected_area) < .03*expected_area
            restored.delete(verts)
        # Separate committed gestures across the saddle from the clean base.
        for distance in (-.1, .1):
            assert ops.ngon_translate_topology(distance=distance) == {'FINISHED'}
            index_mesh(bm)
            assert len(RotationSession(bm, bm.faces.active).faces) == len(restored.faces)
        back = RotationSession(bm, bm.faces.active)
        assert all(min((v.co-p).length for v in back.verts) < 2e-5 for p in original)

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

def rail(z=1):
    bm = bmesh.new()
    verts = [bm.verts.new(p) for p in [(0,0,0),(4,0,0),(4,1,0),(1,1,0),(1,-1 if not z else 0,z),(4,-1 if not z else 0,z)]]
    for ids in [(0,1,2,3),(1,0,4,5),(0,3,4)]:
        bm.faces.new([verts[i] for i in ids])
    index_mesh(bm)
    verts[0].select_set(True)
    return bm

for z, factor, valid in [(1,.6,True),(0,.25,False),(0,.6,False),(1,1,False)]:
    bm = rail(z)
    try:
        commit_grab(bm,'SLIDE',(1,0,0),factor,False,vertex=True,weld=False)
        assert valid
        assert bm.faces[2].normal.dot(Vector((1,-1,-1)).normalized()) < 0
    except ValueError:
        assert not valid
        assert bm.verts[0].co.x == 0
    bm.free()


from ngon_low_poly.geometry.replacement import Replacement
for z in (0., .01):
    repair = Replacement([(0,0,0),(1,0,0),(1,1,0),(0,1,0),(.5,-.001,z)],
                         {0:[0,1,2,3], (0,1):[1,0,4]}, {0:None,(0,1):None}, {0,(0,1)})
    repair.absorb_slivers(.02)
    assert len(repair.loops) == (2 if z else 1)
    bm = bmesh.new()
    verts, panels = repair.build(bm, closed=False)
    assert len(verts) == 5 and (z or len(panels[0].verts) == 5)
    bm.free()


from ngon_low_poly.geometry.strategies import bridge_fit
bm = rail()
session = RotationSession(bm, bm.faces[0])
for normal in [(0,0,1),(.05,0,1)]:
    from ngon_low_poly.geometry.planes import Plane
    verts, panels = bridge_fit(session, Plane.through(normal, (0,0,.12)))
    assert len(panels) == 3
    assert all(abs(v.co.y)<1e-6 for v in panels[1].verts)
    assert panels[2].normal.dot(session.faces[2].normal)<.99999
    session.delete(verts)
bm.free()


if available('test rock'):
    for ids, winner in [((12,6),'ACTIVE'), ((13,3),'AVERAGE'),
                        ((23,1),'AVERAGE')]:
        counts = {}
        for mode in ('ACTIVE','AVERAGE','AUTO'):
            bm = read('test rock')
            ops.select_all(action='DESELECT')
            for idx in ids:
                bm.faces[idx].select_set(True)
            bm.faces.active = bm.faces[ids[0]]
            result = ops.ngon_merge(**({} if mode=='AUTO' else {'mode':mode}))
            counts[mode] = len(bm.faces) if result == {'FINISHED'} else float('inf')
        assert counts['AUTO'] == counts[winner] < max(counts.values()), counts


# Near-parallel quads can force a third panel onto their common plane.
if available('make planar'):
    for a,c in ((488,490),(491,498),(494,491),(498,495),(502,495)):
        for mode in ('ACTIVE','AVERAGE','AUTO'):
            bm = read('make planar')
            ops.select_all(action='DESELECT')
            f,g = bm.faces[a],bm.faces[c]
            assert f.normal.dot(g.normal) > .99998
            target = f.normal.copy()
            if mode == 'AVERAGE':
                target = (f.normal*f.calc_area()+g.normal*g.calc_area()).normalized()
            f.select_set(True)
            g.select_set(True)
            bm.faces.active = f
            before = {v:v.co.copy() for v in bm.verts}
            count = len(bm.faces)
            assert ops.ngon_merge(mode=mode) == {'FINISHED'}
            assert len(bm.faces) == count-1 and not warped(bm.faces.active)
            assert (bm.faces.active.normal-target).length < 1e-5
            assert max((v.co-p).length for v,p in before.items() if v.is_valid) < .005

from ngon_low_poly.geometry.strategies import merge_selection
if available('test rock'):
    bm = read('test rock').copy()
    index_mesh(bm)
    messages = []
    merge_selection(bm,[23,1],23,None,False,True,report=messages.append)
    assert 'Using Average' in messages[0] and 'Active face 23' in messages[0]
    assert 'fixed:' in messages[0] and 'hinge:' in messages[0]
    bm.free()

# Flap rotates around the shared Y edge. The outer wall contains both
# the old and rotated outer edge, so a rigid hinge is compatible.
from ngon_low_poly.geometry.topology import merge_region
for strategy in ('fixed','hinge'):
    bm = bmesh.new()
    v = [bm.verts.new((x,y,z)) for x,z in ((-1,0),(0,0),(.8,.6),(1.2,-.6)) for y in (0,1)]
    for i in (0,2,4):
        bm.faces.new([v[i],v[i+2],v[i+3],v[i+1]])
    index_mesh(bm)
    wall = bm.faces[2]
    n = wall.normal.copy()
    result = merge_region(bm,[0,1],0,False,strict=True,strategy=strategy)
    index_mesh(bm)
    assert len(bm.faces)==2 and len(result.verts)==6 and len(wall.verts)==4
    assert (n-wall.normal).length < 1e-5 and abs(v[4].co.x-1)<1e-5
    assert all(abs(w.co.z)<1e-5 for w in result.verts)
    validate(bm,{})
    bm.free()

bm = bmesh.new()
a,b,c,d = [bm.verts.new(p) for p in [(0,0,0),(1,0,0),(1,1,0),(0,1,.2)]]
bm.faces.new([a,b,c])
bm.faces.new([a,c,d])
index_mesh(bm)
merge_selection(bm,[0,1],0,None,False,True)
assert len(bm.faces)==1 and all(abs(v.co.z)<1e-6 for v in bm.verts)
bm.free()


def seam_mesh(protected):
    bm = bmesh.new()
    verts = [bm.verts.new(p) for p in [(0,0,0),(1,0,0),(2,0,0),(2,1,0),(1,1,0),(0,1,0),(0,0,-1),(2,0,-1)]]
    for ring in ((0,1,4,5),(1,2,3,4),(2,1,0,6,7)):
        bm.faces.new([verts[i] for i in ring])
    index_mesh(bm)
    if protected:
        bm.edges.get((verts[0],verts[1])).seam = True
    merge_selection(bm,[0,1],0,False,False,True)
    assert len(bm.faces) == 2 and len(bm.verts) == (8 if protected else 7)
    assert verts[4].is_valid and verts[1].is_valid == protected
    validate(bm,{})
    bm.free()

seam_mesh(False)
seam_mesh(True)


if available('lag spike with rotate and translate'):
    from types import SimpleNamespace as NS
    from ngon_low_poly.operators.face_rotate_topology import FaceTranslateTopology
    bm = read('lag spike with rotate and translate')
    before = {v: v.co.copy() for v in bm.verts}
    ctx = NS(edit_object=bpy.context.edit_object,
             area=NS(type='VIEW_3D', tag_redraw=lambda:None, header_text_set=lambda text:None),
             window_manager=NS(modal_handler_add=lambda tool:None))
    tool = type('Tool', FaceTranslateTopology.__bases__[:-1], {})()

    def event(key, distance=0):
        return NS(type=key, value='PRESS', mouse_x=distance/getattr(tool,'units_per_pixel',1),
                  mouse_y=0, ctrl=False, alt=False, shift=False)

    assert tool.invoke(ctx,event('G')) == {'RUNNING_MODAL'}
    tool.modal(ctx,event('MOUSEMOVE',.025))
    first = sorted(tuple(v.co) for v in tool.session.preview)
    tool.modal(ctx,event('MOUSEMOVE',.03))
    tool.modal(ctx,event('MOUSEMOVE',.025))
    assert first == sorted(tuple(v.co) for v in tool.session.preview)
    assert len(tool.session.section_cache) <= 12
    tool.modal(ctx,event('MOUSEMOVE',-.05))
    limit = tool.distance
    assert tool.limited and abs(limit) < 1e-5
    tool.modal(ctx,event('MOUSEMOVE',-.06))
    assert tool.limited and tool.distance == limit
    tool.modal(ctx,event('MOUSEMOVE',.002))
    assert not tool.limited and abs(tool.distance-.002)<1e-6
    tool.modal(ctx,event('ESC',.002))
    assert len(bm.verts)==len(before) and all(v.co == p for v,p in before.items())


if available('locked edge'):
    for sign in (1,-1):
        for op, args in [(ops.ngon_move_edge_topology, dict(distance=.01*sign)),
                         (ops.ngon_rotate_edge_topology, dict(angle=.05*sign, axis=(1,0,0)))]:
            bm = read('locked edge')
            assert op(**args) == {'CANCELLED'}
            assert {v.index for v in bm.faces[104].verts} == {407,448,873}
            assert ops.ngon_repair_island(seed=283, remove=103) == {'CANCELLED'}
            assert ops.ngon_repair_island(seed=283, remove=104) == {'FINISHED'}
            index_mesh(bm)
            edge, = [e for e in bm.edges if e.select]
            original = [v.co.copy() for v in edge.verts]
            assert op(**args) == {'FINISHED'}
            edge, = [e for e in bm.edges if e.select]
            assert all(e.is_manifold for e in bm.edges if not e.hide)
            assert any(min((v.co-p).length for p in original)>1e-5 for v in edge.verts)


if available('locked edge'):
    bm = read('locked edge')
    count = len(bm.faces)
    assert ops.ngon_repair_island(seed=283, remove=-1) == {'FINISHED'}
    assert {e.index for e in bm.edges if e.select} == {710,1587,1597}
    assert len(bm.faces) == count
    assert ops.ngon_repair_island(seed=283, remove=104) == {'CANCELLED'}


bpy.ops.object.mode_set(mode='OBJECT')
ops.primitive_cube_add()
bpy.ops.object.mode_set(mode='EDIT')
ops.select_mode(type='FACE')
bpy.context.tool_settings.transform_pivot_point = 'MEDIAN_POINT'
# Adjacent selected planes move together. Cubes keep their connectivity,
# while the four-plane corners of an octahedron have to split.
for shape in ('cube','octahedron'):
    for command in ('G','R'):
        for sign in (1,-1):
            clear()
            bm = mesh()
            if shape == 'cube':
                bmesh.ops.create_cube(bm, size=2)
            else:
                a,b,c,d,p,q = [bm.verts.new(co) for co in (
                    (1,0,0),(0,1,0),(-1,0,0),(0,-1,0),(0,0,1),(0,0,-1))]
                for x,y in [(a,b),(b,c),(c,d),(d,a)]:
                    bm.faces.new((p,x,y))
                    bm.faces.new((q,y,x))
            index_mesh(bm)
            if shape == 'cube':
                f = bm.faces[0]
                g = next(h for h in f.edges[0].link_faces if h != f)
            else:
                f = next(h for h in bm.faces if set(h.verts) == {p,a,b})
                g = next(h for h in bm.faces if set(h.verts) == {q,a,b})
            for panel in (f,g):
                panel.select_set(True)
            bm.faces.active = f
            stationary = [plane(h) for h in bm.faces if not h.select]
            if command == 'G':
                result = ops.ngon_translate_topology(distance=sign*.05)
            else:
                result = ops.ngon_rotate_topology(angle=sign*.06, axis=(0,1,0))
            assert result == {'FINISHED'}
            assert len(bm.verts) == (8 if shape=='cube' else 10), (shape,command,sign,len(bm.verts))
            assert bm.faces.active.select and sum(h.select for h in bm.faces) == 2
            for t in stationary:
                assert any(not h.select and h.normal.dot(Vector(t.normal)) > .99999
                           and all(abs(v.co.dot(Vector(t.normal))-t.offset)<1e-5 for v in h.verts)
                           for h in bm.faces)
            validate(bm, {})

assert not hasattr(bpy.context.window_manager, 'ngon_face_resolution')
for op in (ops.ngon_translate_topology, ops.ngon_rotate_topology):
    assert 'resolution' not in op.get_rna_type().properties

if available('lag spike with rotate and translate'):
    bm = read('lag spike with rotate and translate')
    face = bm.faces.active
    for distance, mode, method in [(.02,'FIT','Fit neighbors'),(-.02,'PROJECT','Project and split')]:
        for choice in ('AUTO',mode):
            session = RotationSession(bm, face, choice)
            verts, faces = session.translate(distance)
            assert session.method == method
            assert (len(faces) == len(session.faces)) == (mode == 'FIT')
            session.delete(verts)
        try:
            RotationSession(bm, face, 'FIXED').translate(distance)
        except ValueError:
            pass
        else:
            raise AssertionError("Fixed mode silently relaxed a support")


if available('two edge slide'):
    from types import SimpleNamespace as NS
    from mathutils import Matrix
    from mathutils.geometry import intersect_line_line
    from ngon_low_poly.operators.edge_grab import EdgeGrab
    from ngon_low_poly.operators.projection import DragView

    for first in ('LEFT_ALT', 'LEFT_CTRL', 'CTRL_ONLY'):
        bm = read('two edge slide')
        ctx = NS(edit_object=bpy.context.edit_object,
                 area=NS(tag_redraw=lambda:None, header_text_set=lambda text:None),
                 region=NS(type='WINDOW', width=800, height=800, x=0, y=0),
                 region_data=NS(perspective_matrix=Matrix.Diagonal((.4,.4,.4,1))))
        view = DragView(ctx)
        def mouse(key, co, ctrl=False, value='PRESS'):
            x,y = view.project(co)[0]+view.size
            return NS(type=key, value=value, mouse_x=x, mouse_y=y, ctrl=ctrl, shift=False)
        start = bm.verts[36].co.copy()
        hit, other = intersect_line_line(*(bm.verts[i].co for i in (36,37,35,34)))
        assert (hit-other).length < 1e-6
        original = {v:v.co.copy() for v in bm.verts}
        drag = EdgeGrab()
        drag.bm, drag.mesh, drag.adaptive = bm, ctx.edit_object.data, True
        drag.start_patch(ctx, mouse('G',start), 'SLIDE')
        drag.modal(ctx, mouse('MOUSEMOVE',start+Vector((0,.1,0))))
        assert not drag.patch_error and any(v.co != co for v,co in original.items())
        if first == 'CTRL_ONLY':
            drag.modal(ctx, mouse('MOUSEMOVE',hit))
            assert drag.extend and not drag.weld
            drag.modal(ctx, mouse('LEFT_CTRL',hit,True))
        else:
            drag.modal(ctx, mouse(first,hit,first=='LEFT_CTRL'))
            drag.modal(ctx, mouse('MOUSEMOVE',hit,first=='LEFT_CTRL'))
            drag.modal(ctx, mouse('LEFT_CTRL' if first=='LEFT_ALT' else 'LEFT_ALT',hit,True))
        if first == 'CTRL_ONLY':
            for enabled in (True, False, True):
                drag.modal(ctx, mouse('P',hit,True))
                assert not drag.patch_error, drag.patch_error
                assert len(bm.verts) == len(original)-int(enabled)
            drag.modal(ctx, mouse('MOUSEMOVE',start+Vector((0,.1,0))))
            drag.modal(ctx, mouse('MOUSEMOVE',hit,True))
            assert len(bm.verts) == len(original)-1 and drag.weld
            preview = sorted(tuple(v.co) for v in bm.verts)
            EdgeGrab.preview_repairs = False
        else:
            assert drag.weld and (bm.verts[35].co-bm.verts[36].co).length < 1e-6
        if first == 'LEFT_ALT':
            drag.modal(ctx, mouse('LEFT_CTRL',hit,False,'RELEASE'))
            assert not drag.weld and (bm.verts[35].co-bm.verts[36].co).length > 1e-5
            assert drag.modal(ctx,mouse('ESC',hit)) == {'CANCELLED'}
            assert all(v.co == p for v,p in original.items())
            continue
        assert drag.modal(ctx,mouse('LEFTMOUSE',hit,True)) == {'FINISHED'}
        assert len(bm.verts)==len(original)-1 and sum(e.select for e in bm.edges)==1
        assert not any(warped(f) for f in bm.faces)
        validate(bm,{})
        committed = sorted(tuple(v.co) for v in bm.verts)
        if first == 'CTRL_ONLY':
            assert preview == committed
        bm = read('two edge slide')
        assert ops.ngon_move_edge_topology(grab_mode='SLIDE', factor=drag.factor,
            extend=drag.extend, slide_data=drag.slide_data) == {'FINISHED'}
        assert len(bm.verts)==len(committed)
        assert all((Vector(p)-Vector(q)).length<1e-6
                   for p,q in zip(committed,sorted(tuple(v.co) for v in bm.verts)))

from types import SimpleNamespace as NS
from mathutils import Matrix
from ngon_low_poly.operators.face_rotate_topology import FaceTranslateTopology
bpy.ops.object.mode_set(mode='OBJECT')
ops.primitive_cube_add()
bpy.ops.object.mode_set(mode='EDIT')
ops.select_mode(type='FACE')
bm = mesh()
ctx = NS(edit_object=bpy.context.edit_object,
         area=NS(type='VIEW_3D',tag_redraw=lambda:None,header_text_set=lambda text:None),
         region=NS(type='WINDOW',width=800,height=800,x=0,y=0),
         region_data=NS(perspective_matrix=Matrix.Diagonal((.4,.4,.4,1))),
         window_manager=NS(modal_handler_add=lambda tool:None))

def vertical(key,y=0):
    return NS(type=key,value='PRESS',mouse_x=400,mouse_y=400+y,ctrl=False,shift=False)

for multi in (False,True):
    ops.select_all(action='DESELECT')
    face = max(bm.faces,key=lambda f:f.normal.y)
    face.select_set(True)
    bm.faces.active = face
    if multi:
        max(bm.faces,key=lambda f:f.normal.x).select_set(True)
    tool = type('Drag',FaceTranslateTopology.__bases__[:-1],{})()
    assert tool.invoke(ctx,vertical('G')) == {'RUNNING_MODAL'}
    tool.modal(ctx,vertical('MOUSEMOVE',16))
    assert abs(tool.distance-.1)<1e-5
    assert abs(bm.faces.active.calc_center_median().y-1.1)<1e-5
    assert tool.modal(ctx,vertical('ESC')) == {'CANCELLED'}
    assert abs(bm.faces.active.calc_center_median().y-1)<1e-5

addon.unregister()
print('Modeling checks passed')
