"""Run in background Blender with factory settings."""
import sys
from math import atan, sqrt
from types import SimpleNamespace
from pathlib import Path
import bpy
import bmesh
from mathutils import Matrix, Vector

source = sys.argv[-1] if '--' in sys.argv else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(source))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh
from ngon_low_poly.simplification.normal_clustering import clusters

ops = bpy.ops.mesh
addon.register()


def mesh():
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    index_mesh(bm)
    return bm


def setup(points=None, faces=None):
    if bpy.context.mode == 'EDIT_MESH':
        bpy.ops.object.mode_set(mode='OBJECT')
    if points is None:
        ops.primitive_cube_add()
    else:
        data = bpy.data.meshes.new("Test")
        data.from_pydata(points, [], faces)
        obj = bpy.data.objects.new("Test", data)
        bpy.context.collection.objects.link(obj)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_mode(type='FACE')
    ops.select_all(action='DESELECT')
    bm = mesh()
    face = max(bm.faces, key=lambda f: f.normal.z)
    face.select_set(True)
    bm.faces.active = face
    return bm


def corner(bm, vertex):
    ops.select_mode(type='VERT')
    ops.select_all(action='DESELECT')
    vertex.select_set(True)


def pick_edge(bm, edge):
    ops.select_mode(type='EDGE')
    ops.select_all(action='DESELECT')
    edge.select_set(True)
    bm.select_history.add(edge)


def test_drag(cls):
    # Drive the modal callbacks against a live edit mesh without a GUI window.
    methods = {k: v for k, v in vars(cls).items() if not k.startswith('_')}
    tool = type("DragHarness", cls.__bases__[:-1], methods)()
    tool.parallel = False
    bm = setup()
    ctx = SimpleNamespace(edit_object=bpy.context.edit_object,
                          tool_settings=bpy.context.tool_settings, scene=bpy.context.scene,
                          area=SimpleNamespace(type='VIEW_3D', tag_redraw=lambda: None,
                                               header_text_set=lambda text: None),
                          window_manager=SimpleNamespace(modal_handler_add=lambda op: None))
    window = SimpleNamespace(type='WINDOW', x=30, y=20, width=800, height=600)
    ctx.area.regions = [window]
    ctx.region = SimpleNamespace(type='UI')
    ctx.region_data = None
    view = SimpleNamespace(view_matrix=Matrix.Identity(4), perspective_matrix=Matrix.Identity(4))
    ctx.space_data = SimpleNamespace(region_3d=view)
    ctx.window = SimpleNamespace(cursor_warp=lambda x,y: None)

    def event(name, x=0, shift=False, y=0):
        # Replay the original geometric limit cases at equivalent pitches.
        if (cls.bl_idname in {'mesh.ngon_rotate', 'mesh.ngon_rotate_topology'}
                and max(abs(x), abs(y)) >= 100 and not shift
                and getattr(tool, 'axis_name', 'D') == 'D'):
            from math import hypot, pi
            radius = hypot(x, y)
            gain = 880 * atan(radius / 220) / (pi * radius)
            x, y = x * gain, y * gain
        return SimpleNamespace(type=name, mouse_x=430+x, mouse_y=320+y,
                               shift=shift, ctrl=False, value='PRESS')

    before = [v.co.copy() for v in bm.verts]
    if 'edge' in cls.bl_idname or cls.bl_idname == 'mesh.ngon_translate_topology':
        if 'edge' in cls.bl_idname:
            view.perspective_matrix[1][3] = -1
            edge = next(e for e in bm.edges if all(v.co.y > 0 and v.co.z > 0 for v in e.verts))
            pick_edge(bm, edge)
        for key in ('ESC', 'LEFTMOUSE'):
            assert tool.invoke(ctx, event('LEFTMOUSE')) == {'RUNNING_MODAL'}
            tool.modal(ctx, event('MOUSEMOVE', 45, y=60))
            if 'move_edge' in cls.bl_idname:
                hinged = [v.co.copy() for v in bm.verts if not v.hide]
                tool.modal(ctx, event('P', 45))
                assert hinged != [v.co for v in bm.verts if not v.hide]
                tool.modal(ctx, event('P', 45))
                assert all(min((v.co-p).length for v in bm.verts if not v.hide) < 1e-5
                           for p in hinged)
            if 'edge' in cls.bl_idname:
                tool.modal(ctx, event('Z', 45, y=60))
            assert not tool.limited and before != [v.co for v in bm.verts if not v.hide]
            tool.modal(ctx, event(key))
            assert all(not v.hide for v in bm.verts)
            assert (before == [v.co for v in bm.verts]) == (key == 'ESC')
        return
    if cls.bl_idname == 'mesh.ngon_slide_cut':
        corner(bm, bm.verts[0])
        tool.invoke(ctx, event('LEFTMOUSE'))
        tool.modal(ctx, event('MOUSEMOVE', 100))
        assert len(bm.faces.active.verts) == 3 and bm.faces.active.select
        tool.modal(ctx, event('MOUSEMOVE', 250))
        assert not tool.limited and sum(not v.hide for v in bm.verts) == 7
        tool.modal(ctx, event('MOUSEMOVE', 400))
        assert not tool.limited and len(bm.faces.active.verts) == 6
        tool.modal(ctx, event('MOUSEMOVE', 0))
        assert before == [v.co for v in bm.verts]
        tool.modal(ctx, event('MOUSEMOVE', 150))
        assert tool.modal(ctx, event('ESC')) == {'CANCELLED'}
        assert before == [v.co for v in bm.verts]
        assert [v for v in bm.verts if v.select] == [mesh().verts[0]]
        return
    assert tool.invoke(ctx, event('LEFTMOUSE')) == {'RUNNING_MODAL'}
    tool.modal(ctx, event('MOUSEMOVE', 50))
    assert before != [v.co for v in bm.verts]
    if cls.bl_idname == 'mesh.ngon_rotate_topology':
        tool.modal(ctx, event('MOUSEMOVE', 3300, y=3300))
        assert tool.anchor is not None and not tool.limited, (tool.angle,tool.anchor)
        assert max(v.co.z for v in bm.verts if not v.hide) <= 21.0001
        tool.modal(ctx, event('MOUSEMOVE', 10))
        assert tool.anchor is None
        for x in (5000, 10000):
            for y in (-1, 0, 1, 0, -1):
                tool.modal(ctx, event('MOUSEMOVE', x, y=y))
                assert tool.anchor is not None and not tool.limited
                assert abs(tool.angle - atan(x / 220)) < 1e-6
        assert 20.99 < max(v.co.z for v in bm.verts if not v.hide) <= 21.00001
        tool.modal(ctx, event('MOUSEMOVE', 550))
        assert not tool.limited and sum(not f.hide for f in bm.faces) == 5
        tool.modal(ctx, event('MOUSEMOVE', 20))
        assert sum(not f.hide for f in bm.faces) == 6
        tool.modal(ctx, event('MOUSEMOVE', 0))
        assert before == [v.co for v in bm.verts]
        tool.modal(ctx, event('MOUSEMOVE', -550))
        assert tool.modal(ctx, event('ESC')) == {'CANCELLED'}
        assert before == [v.co for v in bm.verts]
        tool.invoke(ctx, event('LEFTMOUSE'))
        tool.modal(ctx, event('MOUSEMOVE', 550))
        assert tool.modal(ctx, event('LEFTMOUSE')) == {'FINISHED'}
        assert len(mesh().verts) == 6 and len(mesh().faces) == 5
        assert all(not v.hide for v in bm.verts) and bm.faces.active.select
        return
    if cls.bl_idname == 'mesh.ngon_translate':
        assert abs(bm.faces.active.calc_center_median().z - 1.5) < 1e-5
        tool.modal(ctx, event('MOUSEMOVE', -300))
        assert tool.limited and -2 < tool.distance < -1.999
        assert -1 < bm.faces.active.calc_center_median().z < -.999
        tool.modal(ctx, event('MOUSEMOVE', 0))
        tool.modal(ctx, event('MOUSEMOVE', 50, True))
        assert abs(bm.faces.active.calc_center_median().z - 1.05) < 1e-5
    else:
        assert bm.faces.active.normal.x > .1
        tool.modal(ctx, event('MOUSEMOVE', 270, y=270))
        assert tool.anchor is not None and not tool.limited, (tool.angle,tool.anchor)
        pinned = tool.anchor.copy()
        high = max(v.co.z for v in bm.verts)
        tool.modal(ctx, event('MOUSEMOVE', 330, y=330))
        assert min((v.co-pinned).length for v in bm.faces.active.verts) < 1e-5
        assert max(v.co.z for v in bm.verts) > high + .5
        assert abs(max(v.co.z for v in bm.verts) - 5) < 1e-4
        tool.modal(ctx, event('MOUSEMOVE', y=100))
        assert tool.anchor is None
        assert bm.faces.active.normal.y > .4
        tool.modal(ctx, event('MOUSEMOVE'))
        assert before == [v.co for v in bm.verts]
        tool.modal(ctx, event('MOUSEMOVE', -50))
        assert bm.faces.active.normal.x < -.1
        tool.modal(ctx, event('Y'))
        assert abs(bm.faces.active.normal.x) > .1
        tool.modal(ctx, event('D', y=-50))
        assert bm.faces.active.normal.y < -.1
        for y in (-1, 0, 1, 0, -1):
            tool.modal(ctx, event('MOUSEMOVE', 900, y=y))
            assert tool.anchor is not None and not tool.limited
            assert abs(max(v.co.z for v in bm.verts) - 7.182) < .011
        tool.modal(ctx, event('MOUSEMOVE', -550))
        assert not tool.limited and bm.faces.active.normal.x < -.8
        tool.modal(ctx, event('MOUSEMOVE', -20))
        assert not tool.limited and -.1 < bm.faces.active.normal.x < 0
        view.view_matrix = Matrix.Rotation(1.5707963, 4, 'Z')
    assert tool.modal(ctx, event('ESC')) == {'CANCELLED'}
    assert before == [v.co for v in bm.verts]
    tool.invoke(ctx, event('LEFTMOUSE'))
    tool.modal(ctx, event('MOUSEMOVE', 60))
    if cls.bl_idname == 'mesh.ngon_rotate':
        assert bm.faces.active.normal.y < -.2
        previous = bm.faces.active.normal.copy()
        tool.modal(ctx, event('MOUSEMOVE', 60, True))
        assert (previous - bm.faces.active.normal).length < 1e-6
        tool.modal(ctx, event('MOUSEMOVE', -480, True))
        assert -.04 < bm.faces.active.normal.y < -.01
        tool.modal(ctx, event('X', 60))
        tool.modal(ctx, event('MOUSEMOVE', -300))
        assert tool.limited and -1.49 < tool.angle < -1.47, tool.angle
    else:
        tool.modal(ctx, event('MOUSEMOVE', -300))
    assert tool.limited
    accepted = [v.co.copy() for v in bm.verts]
    assert tool.modal(ctx, event('LEFTMOUSE')) == {'FINISHED'}
    assert before != accepted == [v.co for v in bm.verts]


test_drag(addon.operators.face_translate.FaceTranslate)
test_drag(addon.operators.face_rotate.FaceRotate)
test_drag(addon.operators.face_rotate_topology.FaceRotateTopology)


def test_pivots():
    settings = bpy.context.tool_settings
    cursor = bpy.context.scene.cursor
    previous, location = settings.transform_pivot_point, cursor.location.copy()
    try:
        for command, edge in ((ops.ngon_rotate, False), (ops.ngon_rotate_topology, False),
                              (ops.ngon_rotate_edge, True), (ops.ngon_rotate_edge_topology, True)):
            for mode in ('ACTIVE_ELEMENT', 'CURSOR'):
                bm = setup()
                obj = bpy.context.edit_object
                obj.location = (2, -3, 4)
                obj.rotation_euler = (.2, .4, .7)
                obj.scale = (2, .6, 1.3)
                bpy.context.view_layer.update()
                face = bm.faces.active
                vertex = max(face.verts, key=lambda v: sum(v.co))
                if edge:
                    pick_edge(bm, next(e for e in face.edges if all(v.co.x > 0 for v in e.verts)))
                point = vertex.co.copy()
                settings.transform_pivot_point = mode
                if mode == 'ACTIVE_ELEMENT':
                    bm.select_history.add(vertex)
                else:
                    cursor.location = obj.matrix_world @ point
                assert command(axis=(1,0,0), angle=.12) == {'FINISHED'}, (command, mode)
                assert min((v.co-point).length for v in bm.verts) < 1e-5, (command, mode)
                assert any(abs(v.co.z-1) > .1 for v in bm.verts if v.select)
        bm = setup([(0,0,0),(4,0,0),(2,2,0),(0,2,0)], [(0,1,2,3)])
        settings.transform_pivot_point = 'BOUNDING_BOX_CENTER'
        from ngon_low_poly.operators.face_rotate import transform_pivot
        assert transform_pivot(bpy.context, bm, bm.faces.active) == Vector((2,1,0))
        for mode in ('MEDIAN_POINT', 'INDIVIDUAL_ORIGINS'):
            settings.transform_pivot_point = mode
            assert transform_pivot(bpy.context, bm, bm.faces.active) is None
    finally:
        settings.transform_pivot_point = previous
        cursor.location = location


test_pivots()


def test_group_transform():
    for adaptive in (False, True):
        move = ops.ngon_translate_topology if adaptive else ops.ngon_translate
        rotate = ops.ngon_rotate_topology if adaptive else ops.ngon_rotate
        bm = setup([(x, y, 0) for x in (0, 1, 2, 4, 5) for y in (0, 1)],
                   [(0,2,3,1), (2,4,5,3), (6,8,9,7)])
        ops.select_all(action='SELECT')
        assert move(distance=.2) == {'FINISHED'}
        assert all(abs(v.co.z-.2) < 1e-5 for v in bm.verts)
        settings = bpy.context.tool_settings
        previous = settings.transform_pivot_point
        settings.transform_pivot_point = 'INDIVIDUAL_ORIGINS'
        try:
            assert rotate(axis=(0,1,0), angle=2.) == {'FINISHED'}
        finally:
            settings.transform_pivot_point = previous
        assert all(f.select and f.normal.z < 0 for f in bm.faces)
        for ids, x in ((range(6),1.), (range(6,10),4.5)):
            center = sum((bm.verts[i].co for i in ids), Vector()) / len(ids)
            assert (center-Vector((x,.5,.2))).length < 1e-5
        assert all(abs(e.calc_length()-1.) < 1e-5 for e in bm.edges)


test_group_transform()

for rotate, slope, expected in ((ops.ngon_rotate, 1.5, 5), (ops.ngon_rotate_topology, 15, 21)):
    bm = setup()
    assert rotate(axis=(-1,1,0), angle=atan(slope*sqrt(2))) == {'FINISHED'}
    assert abs(max(v.co.z for v in mesh().verts) - expected) < .002, (slope, max(v.co.z for v in bm.verts))
test_drag(addon.operators.slide_cut.SlideCut)


def test_topology():
    from ngon_low_poly.operators.face_rotate_topology import RotationSession
    from ngon_low_poly.geometry.constraints import plane
    bm = setup()
    face = bm.faces.active
    for edge in bm.edges:
        edge.seam = True
    session = RotationSession(bm, face)
    original = [v.co.copy() for v in bm.verts]
    for angle, size in [(1.2, 6), (0.1, 8), (-1.2, 6)]:
        target = plane(face).rotated((1,0,0), face.calc_center_median(), angle)
        session.show(session.generate(target))
        assert len([v for v in bm.verts if not v.hide]) == size
    session.restore()
    assert original == [v.co for v in bm.verts]
    assert bm.faces.active == face and face.select
    assert ops.ngon_rotate_topology(angle=1.2) == {'FINISHED'}
    assert len(mesh().verts) == 6 and len(mesh().faces) == 5
    assert all(e.is_manifold for e in mesh().edges)
    assert sum(e.seam for e in mesh().edges) == 8

    for angle in (.12, -.12):
        bm = setup([(-1,-1,0),(1,-1,0),(1,1,0),(-1,1,0),(0,0,1)],
                   [(0,1,4),(1,2,4),(2,3,4),(3,0,4),(3,2,1,0)])
        assert ops.ngon_rotate_topology(angle=angle) == {'FINISHED'}
        assert len(mesh().verts) == 6 and len(mesh().faces) == 5
        assert all(e.is_manifold for e in mesh().edges)

    outline = [(0,0), (2,0), (2,1), (1,1), (1,2), (0,2)]
    points = [(x,y,z) for z in (-1,1) for x,y in outline]
    caps = [tuple(reversed(range(6))), tuple(range(6,12))]
    walls = [(i,(i+1)%6,(i+1)%6+6,i+6) for i in range(6)]
    bm = setup(points, caps + walls)
    assert ops.ngon_rotate_topology(angle=.2) == {'FINISHED'}
    assert len(mesh().verts) == 12 and len(mesh().faces.active.verts) == 6

    # A pyramid on the front wall of a non-convex island.
    pyramid = [(0,1,12), (1,7,12), (7,6,12), (6,0,12)]
    bm = setup(points+[(1,-1,0)], caps + walls[1:] + pyramid)
    ops.select_all(action='DESELECT')
    face = bm.faces[-2]
    face.select_set(True)
    bm.faces.active = face
    assert RotationSession(bm, face).solid is None
    assert ops.ngon_rotate_topology(angle=.1) == {'FINISHED'}
    assert len(mesh().verts) == 16
    assert all(e.is_manifold for e in mesh().edges)


test_topology()

for height in (0, .025):
    bm = setup([(-1,0,0),(0,-1,0),(1,0,0),(0,1,height)], [(0,1,2),(0,2,3)])
    crease = bm.edges.get([bm.verts[0],bm.verts[2]])
    crease.seam = True
    assert ops.ngon_simplify(faces=1) == {'FINISHED'}
    assert len(bm.faces) == 2
    crease.seam = False
    if height:
        assert ops.ngon_simplify(faces=1, merge_angle=.001) == {'FINISHED'}
        assert len(bm.faces) == 2
    assert ops.ngon_simplify(faces=1, merge_angle=.05) == {'FINISHED'}
    assert len(bm.faces) == 1 and len(bm.verts) == 4

# Cleanup filters by angle and protects seams even without a count target.
bm = setup([(-1,0,0),(0,-1,0),(1,0,0),(0,1,.025)], [(0,1,2),(0,2,3)])
crease = bm.edges.get([bm.verts[0],bm.verts[2]])
crease.seam = True
assert ops.ngon_clean_planes(angle=.05) == {'FINISHED'} and len(bm.faces) == 2
crease.seam = False
assert ops.ngon_clean_planes(angle=.001) == {'FINISHED'} and len(bm.faces) == 2
ops.select_all(action='DESELECT')
assert ops.ngon_clean_planes(angle=.05,selected_only=True) == {'FINISHED'} and len(bm.faces) == 2
assert ops.ngon_clean_planes(angle=.05) == {'FINISHED'} and len(bm.faces) == 1
assert len(bm.verts) == 4

# A vanishing triangle exposes a redundant straight vertex on two panels.
from ngon_low_poly.geometry.contacts import compact
points = [(0,0,0),(0,0,0),(1,0,0),(2,0,0),(0,1,0),(0,0,1)]
loops = {0:[0,1,2], 1:[0,2,3,4], 2:[1,5,3,2]}
compact(points, loops, {1:0})
assert len(points) == 4 and loops == {1:[0,1,2], 2:[0,3,1]}

# Sliding the base of a U past its bridge yields two independent caps.
outline = [(0,0),(3,0),(3,3),(2,3),(2,1),(1,1),(1,3),(0,3)]
points = [(x,y,z) for z in (-1,1) for x,y in outline]
walls = [(i,(i+1)%8,(i+1)%8+8,i+8) for i in range(8)]
bm = setup(points, [tuple(reversed(range(8))),tuple(range(8,16))] + walls)
ops.select_all(action='DESELECT')
bm.faces[2].select_set(True)
bm.faces.active = bm.faces[2]
assert ops.ngon_translate_topology(distance=-1.5) == {'FINISHED'}
assert len(mesh().faces) == 12 and len(bm.verts) == 16
assert all(e.is_manifold for e in bm.edges)

# Project an isolated n-gon and leave the vertex positions on a plane.
bm = setup([(0,0,0),(2,0,0),(3,1,.2),(1,2,0),(0,1,0)], [(0,1,2,3,4)])
assert ops.ngon_make_planar(preserve=False) == {'FINISHED'}
assert max(abs((v.co-bm.verts[0].co).dot(bm.faces[0].normal)) for v in bm.verts) < 1e-5

# Four triangles meet at a saddle, with alternating uphill/downhill rays.
bm = setup([(0,0,0),(1,0,.5),(0,1,-.5),(-1,0,.5),(0,-1,-.5)],
           [(0,1,2),(0,2,3),(0,3,4),(0,4,1)])
assert ops.ngon_rotate_topology(angle=.08) == {'FINISHED'}
assert len(mesh().verts) == 6 and all(v.is_manifold for v in bm.verts)


def test_cut(edge):
    bm = setup()
    ops.select_mode(type='EDGE' if edge else 'VERT')
    ops.select_all(action='DESELECT')
    item = bm.edges[0] if edge else bm.verts[0]
    item.select_set(True)
    origin = (item.verts[0] if edge else item).co.copy()
    assert ops.ngon_slide_cut(depth=.25) == {'FINISHED'}
    bm = mesh()
    cap = bm.faces.active
    assert cap.select and len(cap.verts) == (4 if edge else 3)
    assert len(bm.verts) == 10 and len(bm.faces) == 7
    assert all(e.is_manifold for e in bm.edges)
    assert all(abs((v.co-origin).dot(cap.normal) + .25) < 1e-5 for v in cap.verts)
    assert all(max(map(abs, f.normal)) > .99999 for f in bm.faces if f != cap)
    assert ops.ngon_translate(distance=-.1) == {'FINISHED'}
    assert all(abs((v.co-origin).dot(cap.normal) + .35) < 1e-5 for v in cap.verts)


test_cut(False)
test_cut(True)

bm = setup()
pick_edge(bm, bm.edges[0])
assert ops.ngon_slide_cut(depth=1.7) == {'FINISHED'}
assert len(mesh().faces) == 5 and len(mesh().verts) == 6
assert all(e.is_manifold for e in bm.edges)


for cls in addon.classes:
    if getattr(cls, 'bl_idname', '').startswith(('mesh.ngon_translate_topology', 'mesh.ngon_move_edge', 'mesh.ngon_rotate_edge')):
        test_drag(cls)

for operation, params in [(ops.ngon_move_edge_topology, dict(distance=.15, parallel=True)),
                          (ops.ngon_rotate_edge_topology, dict(angle=.15, axis=(1,0,0)))]:
    bm = setup([(-1,-1,0),(1,-1,0),(1,1,0),(-1,1,0),(0,0,1)],
               [(0,1,4),(1,2,4),(2,3,4),(3,0,4),(3,2,1,0)])
    pick_edge(bm, bm.edges.get([bm.verts[0], bm.verts[1]]))
    assert operation(**params) == {'FINISHED'}
    assert len(mesh().verts) == 6 and all(e.is_manifold for e in bm.edges)


def test_edge_sweep(split_bottom):
    ring = [(-1,-1),(2,-1),(2,.25),(1.76,.6),(.7,1),(-1,1)]
    points = [(x,y,z) for z in (-1,1) for x,y in ring]
    faces = [(i,(i+1)%6,6+(i+1)%6,6+i) for i in range(6)]
    faces.append(tuple(range(6,12)))
    faces.extend([(5,4,3),(5,3,2,1,0)] if split_bottom else [(5,4,3,2,1,0)])
    bm = setup(points, faces)
    pick_edge(bm, bm.edges.get([bm.verts[10], bm.verts[11]]))
    cls = addon.operators.edge_transform.EdgeMoveTopology
    tool = type('Sweep', cls.__bases__[:-1], {'adaptive': True})()
    tool.bm, tool.parallel, tool.direction = bm, False, 'D'
    tool.setup_edge(bm)
    for y in (.9, .6, .5, .25, .1, .5, .9):
        tool.distance = (y-1)*sqrt(2)
        tool.session.show(tool.generate_preview())
        edge, = [e for e in bm.edges if e.select]
        assert all(abs(v.co.y-y)<1e-5 and abs(v.co.z-y)<1e-5 for v in edge.verts)
        assert abs(max(v.co.x for v in edge.verts) - min(2,2.17142857-.68571429*y,3.35-2.65*y)) < 1e-5
        assert all(e.is_manifold for e in bm.edges if not e.hide)
    tool.session.restore()


test_edge_sweep(False)
test_edge_sweep(True)

# Slide a chain along its neighboring rails, then move it freely.
from ngon_low_poly.geometry.constraints import warped
for move in (ops.ngon_move_edge, ops.ngon_move_edge_topology):
    bm = setup([(x,y,0) for y in range(3) for x in range(3)],
               [(i,i+1,i+4,i+3) for i in (0,1,3,4)])
    pick_edge(bm, bm.edges.get([bm.verts[3], bm.verts[4]]))
    bm.edges.get([bm.verts[4], bm.verts[5]]).select_set(True)
    assert move(grab_mode='SLIDE', factor=.25) == {'FINISHED'}
    assert all(abs(abs(v.co.y-1)-.25)<1e-5 for v in bm.verts if v.select)
    assert move(grab_mode='FREE', offset=(.05,.1,.3)) == {'FINISHED'}
    assert all(abs(v.co.z-.3)<1e-5 for v in bm.verts if v.select)
    assert not any(warped(f) for f in bm.faces)

    bm = setup([(x,y,0) for y in range(4) for x in range(4)],
               [(i,i+1,i+5,i+4) for i in range(11) if i%4 != 3])
    pick_edge(bm, bm.edges.get([bm.verts[5], bm.verts[6]]))
    assert move(grab_mode='FREE', offset=(0,0,.4)) == {'FINISHED'}
    assert all(abs(v.co.z-.4)<1e-5 for v in bm.verts if v.select)
    assert not any(warped(f) for f in bm.faces)

for distance in (-.15, .15):
    bm = setup([(1,0,0),(0,1,0),(-1,0,0),(0,-1,0),(.35,0,1),(0,0,-1)],
               [tri for i in range(4) for tri in ((i,(i+1)%4,4),((i+1)%4,i,5))])
    pick_edge(bm, bm.edges.get([bm.verts[0], bm.verts[1]]))
    assert ops.ngon_move_edge_topology(distance=distance) == {'FINISHED'}
    assert len(mesh().verts) > 6 and all(e.is_manifold for e in bm.edges)

    bm = setup([(x,y,0) for y in range(4) for x in range(4)],
               [(i,i+1,i+5,i+4) for i in range(11) if i%4 != 3])
    pick_edge(bm, bm.edges.get([bm.verts[5], bm.verts[6]]))
    assert ops.ngon_move_edge_topology(distance=distance) == {'FINISHED'}
    edge, = [e for e in mesh().edges if e.select]
    assert all(abs(v.co.z-distance) < 1e-5 for v in edge.verts)
    assert all(len(f.verts) == 4 for f in edge.link_faces)
    assert len(bm.faces) > 9 and all(v.is_manifold for v in bm.verts)

for move in (ops.ngon_move_edge, ops.ngon_move_edge_topology):
    for distance in (-.3, .3):
        bm = setup()
        edge = next(e for e in bm.edges if all(v.co.y > 0 and v.co.z > 0 for v in e.verts))
        fixed = [v.co.copy() for v in bm.verts if v not in edge.verts]
        pick_edge(bm, edge)
        assert move(distance=distance) == {'FINISHED'}
        edge, = [e for e in mesh().edges if e.select]
        assert all(abs(v.co.y - 1 - distance/sqrt(2)) < 1e-5 and
                   abs(v.co.z - v.co.y) < 1e-5 for v in edge.verts)
        assert all(max(f.normal) < .999 for f in edge.link_faces)
        assert all(min((v.co-p).length for v in bm.verts) < 1e-5 for p in fixed)

        bm = setup([(-1,-1,0),(1,-1,0),(1,1,0),(-1,1,0)], [(0,1,2),(0,2,3)])
        pick_edge(bm, bm.edges.get([bm.verts[0], bm.verts[2]]))
        assert move(distance=distance) == {'FINISHED'}
        edge, = [e for e in mesh().edges if e.select]
        assert all(abs(v.co.z-distance) < 1e-5 for v in edge.verts)
        assert all(abs(v.co.z) < 1e-5 for v in bm.verts if v not in edge.verts)

        bm = setup([(x,y,0) for y in (-1,1) for x in (-1,0,1)],
                   [(0,1,4,3),(1,2,5,4)])
        pick_edge(bm, bm.edges.get([bm.verts[1], bm.verts[4]]))
        assert move(distance=distance) == {'FINISHED'}
        assert all(abs(v.co.z - (distance if v.select else 0)) < 1e-5 for v in mesh().verts)

        bm = setup([(x,y,0) for y in range(4) for x in range(4)],
                   [tri for i in range(11) if i%4 != 3
                    for tri in ((i,i+1,i+5),(i,i+5,i+4))])
        pick_edge(bm, bm.edges.get([bm.verts[5], bm.verts[10]]))
        assert move(distance=distance) == {'FINISHED'}
        assert all(abs(v.co.z - (distance if v.select else 0)) < 1e-5 for v in mesh().verts)

for adaptive in (False, True):
    bm = setup()
    edge = next(e for e in bm.edges if all(v.co.y > 0 and v.co.z > 0 for v in e.verts))
    pick_edge(bm, edge)
    move = ops.ngon_move_edge_topology if adaptive else ops.ngon_move_edge
    rotate = ops.ngon_rotate_edge_topology if adaptive else ops.ngon_rotate_edge
    assert move(distance=.2, parallel=True) == {'FINISHED'}
    edge, = [e for e in mesh().edges if e.select]
    assert all(abs(v.co.y-1.141421) < 1e-5 and abs(v.co.z-v.co.y) < 1e-5 for v in edge.verts)
    assert rotate(axis=(0,0,1), angle=.2) == {'FINISHED'}
    edge, = [e for e in mesh().edges if e.select]
    assert abs((edge.verts[0].co-edge.verts[1].co).y) > .3
    assert abs(edge.link_faces[0].normal.dot(edge.link_faces[1].normal)) < 1e-5

bm = setup()
corner(bm, bm.verts[0])
assert ops.ngon_slide_cut(depth=.25) == {'FINISHED'}
assert ops.ngon_translate_topology(distance=-1.3) == {'FINISHED'}
assert len(mesh().faces.active.verts) == 6
assert ops.ngon_translate_topology(distance=1.3) == {'FINISHED'}
assert len(mesh().faces.active.verts) == 3

# Moving a hexagon's rim needs one diagonal, not four triangles.
for distance in (-.2, .2):
    bm = setup([(-1,0,0),(1,0,0),(2,1,0),(1,2,0),(-1,2,0),(-2,1,0)],
               [(0,1,2,3,4,5)])
    pick_edge(bm, bm.edges.get([bm.verts[0], bm.verts[1]]))
    assert ops.ngon_move_edge_topology(distance=distance) == {'FINISHED'}
    assert len(mesh().faces) == 2 and all(len(f.verts) == 4 and not warped(f) for f in bm.faces)

# The active face is fixed, its neighbor hinges, and separate faces rotate
# about their own centers even if their normals differ by 90 or 180 degrees.
bm = setup([(0,0,0),(1,0,0),(1,1,0),(0,1,0),(2,0,1),(2,1,1),
            (3,0,2),(3,1,2),(3,0,3),(5,0,4),(5,1,4),(6,0,4)],
           [(0,1,2,3),(1,4,5,2),(6,7,8),(9,10,11)])
for f in bm.faces:
    f.select_set(True)
bm.faces.active = bm.faces[0]
before = [v.co.copy() for v in bm.verts]
centers = [f.calc_center_median() for f in bm.faces]
assert ops.ngon_transfer_normal() == {'FINISHED'}
assert len(mesh().faces) == 4 and bm.faces.active == bm.faces[0]
assert all(f.select and f.normal.z > .99999 for f in bm.faces)
assert all(bm.verts[i].co == before[i] for i in range(4))
assert abs(bm.verts[4].co.x-1-sqrt(2)) < 1e-5
assert all((bm.faces[i].calc_center_median()-centers[i]).length < 1e-5 for i in (2,3))

# The shared edge stays put while both sides rotate, including the active face.
bm = setup([(0,0,0),(1,0,0),(1,1,0),(0,1,.5)], [(0,1,2),(0,2,3)])
for f in bm.faces:
    f.select_set(True)
expected = (bm.faces[0].normal * bm.faces[0].calc_area() + bm.faces[1].normal * bm.faces[1].calc_area()).normalized()
assert ops.ngon_transfer_normal(mode='AVERAGE') == {'FINISHED'}
assert len(mesh().faces) == 2 and len(bm.edges) == 5
assert all((f.normal-expected).length < 1e-5 for f in bm.faces)
assert bm.verts[0].co.length < 1e-5 and (bm.verts[2].co-Vector((1,1,0))).length < 1e-5

bm = setup([(0,0,0),(1,0,0),(0,1,0),(3,0,2),(3,2,2),(3,0,4),
            (6,0,0),(6,0,1),(7,0,0)], [(0,1,2),(3,4,5),(6,7,8)])
for f in bm.faces:
    f.select_set(True)
bm.faces.active = None
centers = [f.calc_center_median() for f in bm.faces]
assert ops.ngon_transfer_normal(mode='AVERAGE') == {'FINISHED'}
assert all((f.normal-Vector((4,1,1)).normalized()).length < 1e-5 for f in mesh().faces)
assert all((f.calc_center_median()-centers[f.index]).length < 1e-5 for f in bm.faces)

bm = setup()
for f in bm.faces:
    f.select_set(abs(f.normal.z) > .99)
before = [v.co.copy() for v in bm.verts]
assert ops.ngon_transfer_normal(mode='AVERAGE') == {'CANCELLED'}
assert before == [v.co for v in mesh().verts]

# Large regions, concavity, holes and disconnected selections.
for omitted, valid in [(set(),True), ({0},True), ({6},False), (set(range(5,10)),False)]:
    bm = setup([(x,y,0) for y in range(6) for x in range(6)],
               [(i,i+1,i+7,i+6) for i in range(29) if i%6 != 5])
    for f in bm.faces:
        f.select_set(f.index not in omitted)
    before = [tuple(v.co) for v in bm.verts]
    status = ops.ngon_merge(mode='AVERAGE')
    if valid:
        assert status == {'FINISHED'}
        assert len(mesh().faces) == 1 + len(omitted)
        assert len(bm.faces.active.verts) == 20 and bm.faces.active.select
    else:
        assert status == {'CANCELLED'}
        assert len(mesh().faces) == 25 and before == [tuple(v.co) for v in bm.verts]

# A tall box permits extreme tilts without hitting the bottom first.
bm = setup()
for v in bm.verts:
    if v.co.z < 0:
        v.co.z = -100
coords = [v.co.copy() for v in bm.verts]
for rotate in (ops.ngon_rotate, ops.ngon_rotate_topology):
    assert rotate(angle=1.55) == {'CANCELLED'}
    assert coords == [v.co for v in mesh().verts]


bm = setup()
assert ops.ngon_translate(distance=0.5) == {'FINISHED'}
assert all(abs(v.co.z-1.5) < 1e-5 for v in mesh().faces.active.verts)
before = [v.co.copy() for v in mesh().verts]
assert ops.ngon_translate(distance=-2.5) == {'CANCELLED'}
assert before == [v.co for v in mesh().verts]
assert ops.ngon_rotate(angle=0.2) == {'FINISHED'}
assert sum(abs(f.normal.z) < 1e-5 for f in mesh().faces) == 4

for mode in ['AVERAGE', 'ACTIVE']:
    # A fan removes its interior vertex and keeps the entire outer rim.
    bm = setup([(-1,-1,0),(1,-1,.2),(1,1,.4),(-1,1,0),(0,0,.3)],
               [(i,(i+1)%4,4) for i in range(4)])
    for f in bm.faces:
        f.select_set(True)
    normal = sum((f.normal * f.calc_area() for f in bm.faces), Vector()).normalized()
    center = sum((v.co for v in bm.verts if v.index != 4), Vector()) / 4
    if mode == 'ACTIVE':
        normal = bm.faces.active.normal.copy()
        center = bm.faces.active.calc_center_median()
    else:
        bm.faces.active = None
    assert ops.ngon_merge(mode=mode) == {'FINISHED'}
    assert len(mesh().faces) == 1 and len(bm.verts) == 4
    assert bm.faces.active.select and (bm.faces.active.normal-normal).length < 1e-5
    assert all(abs(normal.dot(v.co-center)) < 1e-5 for v in bm.verts)

for mode in ['AVERAGE', 'ACTIVE']:
    bm = setup([(-1,0,0), (0,-1,0), (1,0,0), (0,1,1)], [(0,1,2), (0,2,3)])
    for f in bm.faces:
        f.select_set(True)
    expected = bm.faces.active.normal.copy() if mode == 'ACTIVE' else (
        bm.faces[0].normal * bm.faces[0].calc_area() + bm.faces[1].normal * bm.faces[1].calc_area()).normalized()
    assert ops.ngon_merge(mode=mode) == {'FINISHED'}
    assert len(mesh().faces) == 1 and mesh().faces[0].normal.dot(expected) > .99999

# A remembered Active Face setting must also work after box selection.
for stale in (False, True):
    bm = setup([(-1,0,0), (0,-1,0), (1,0,0), (0,1,1), (3,0,0), (4,0,0), (3,1,0)],
               [(0,1,2), (0,2,3), (4,5,6)])
    for f in bm.faces:
        f.select_set(f.index < 2)
    bm.faces.active = bm.faces[2] if stale else None
    expected = Vector((0,-1,2)).normalized()
    assert ops.ngon_merge(mode='ACTIVE') == {'FINISHED'}
    assert len(bm.faces) == 2 and (bm.faces.active.normal-expected).length < 1e-5

bm = setup()
corner(bm, bm.faces.active.verts[0])
assert ops.move_keep_normals(distance=.25) == {'FINISHED'}
assert len(mesh().faces) == 7

# A raised corner on an octagonal prism only needs one new diagonal.
from math import cos, sin, tau
ring = [(cos(tau*i/8), sin(tau*i/8)) for i in range(8)]
bm = setup([(x,y,z) for z in (0,1) for x,y in ring],
           [tuple(range(8,16)), tuple(reversed(range(8)))] +
           [(i,(i+1)%8,(i+1)%8+8,i+8) for i in range(8)])
corner(bm, bm.verts[8])
for height in (.1, .05):
    assert ops.move_keep_normals(distance=height) == {'FINISHED'}
    bm = mesh()
    assert len(bm.faces) == 11 and any(len(f.verts) == 7 for f in bm.faces)
    assert bm.verts[8] in bm.faces.active.verts and bm.verts[8].select

for pick in ('history', 'pointer', 'vertex'):
    bm = setup([(1,0,0), (0,1,0), (-1,0,0), (0,-1,0), (0,0,1)],
               [(0,1,4), (1,2,4), (2,3,4), (3,0,4), (3,2,1,0)])
    if pick == 'history':
        bm.select_history.add(bm.verts[4])
    elif pick == 'pointer':
        bm.faces[1].select_set(True)
    else:
        corner(bm, bm.verts[4])
    assert ops.vertex_rip_merge_keep_normals(distance=.1, corner_index=4 if pick == 'pointer' else -1) == {'FINISHED'}
    assert len(mesh().verts) == 6
bm = mesh()
ops.select_all(action='DESELECT')
a, b = sorted(bm.verts, key=lambda v: -v.co.z)[:2]
for v in sorted([a,b], key=lambda v: -v.co.xy.length):
    v.select_set(True)
    bm.select_history.add(v)
assert ops.vertex_rip_merge_keep_normals(mode='MERGE') == {'FINISHED'}
assert len(mesh().verts) == 5

bm = setup()
assert ops.ngon_simplify(vertices=6, directions=5, preservation=0) == {'FINISHED'}
assert len(mesh().verts) == 6 and len(clusters(mesh().faces, .001)) == 5
assert all(e.is_manifold for e in mesh().edges)

bm = setup([(0,0,0),(1,0,0),(0,1,0),(2,0,0),(3,0,0),(2,1,.2)],
           [(0,1,2),(3,4,5)])
ops.select_all(action='DESELECT')  # global direction clustering across both islands
assert ops.ngon_simplify(vertices=6, directions=1) == {'FINISHED'}
assert len(clusters(mesh().faces, .001)) == 1
bm = setup([(0,0,0),(1,0,0),(0,1,0),(2,0,0),(3,0,0),(2,1,0)],
           [(0,1,2),(3,5,4)])
assert len(clusters(bm.faces, .001)) == 2
addon.unregister()
print("Blender smoke tests passed")
