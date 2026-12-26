"""Drive preview callbacks on real Blender edit data with a headless UI adapter."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import bpy
import bmesh
from mathutils import Matrix, Vector
from math import atan

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh

addon.register()
ops = bpy.ops.mesh
area = NS(type='VIEW_3D', header_text_set=lambda text: None, tag_redraw=lambda: None)
wm = NS(ngon_adaptive=True, invoke_props_dialog=lambda op, width=300: {'RUNNING_MODAL'},
        modal_handler_add=lambda op: None)
start = NS(ctrl=False, mouse_x=0)
for cls in addon.classes:
    name = getattr(cls, 'bl_idname', '')
    if name not in {'mesh.ngon_merge','mesh.ngon_transfer_normal','mesh.ngon_dissolve_edge','mesh.ngon_dissolve_vertex',
                    'mesh.ngon_make_planar','mesh.ngon_simplify','mesh.move_keep_normals',
                    'mesh.vertex_rip_merge_keep_normals'}:
        continue
    tool = type('Tool',cls.__bases__[:-1],{k:v for k,v in vars(cls).items() if not k.startswith('_')})()
    props = getattr(ops, name.split('.')[1]).get_rna_type().properties
    for prop in props:
        if prop.identifier != 'rna_type' and not prop.is_readonly:
            setattr(tool, prop.identifier, prop.default)
    data = bpy.data.meshes.new('Fixture')
    pts = [(-1,-1,0),(1,-1,0),(1,1,0),(-1,1,0),(0,0,1)]
    faces = [(i,(i+1)%4,4) for i in range(4)]
    if name == 'mesh.vertex_rip_merge_keep_normals':
        faces.append((3,2,1,0))
    if name in {'mesh.ngon_merge','mesh.ngon_transfer_normal','mesh.ngon_dissolve_edge','mesh.ngon_make_planar'}:
        pts = pts[:3] + [(-1,1,.2)]
        faces = [(0,1,2),(2,3,0)] if name != 'mesh.ngon_make_planar' else [(0,1,2,3)]
    data.from_pydata(pts,[],faces)
    obj = bpy.data.objects.new('Fixture',data)
    bpy.context.collection.objects.link(obj)
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(data)
    index_mesh(bm)
    bm.faces.active = bm.faces[0]
    if name.endswith('edge'):
        bm.edges.get([bm.verts[0],bm.verts[2]]).select_set(True)
    elif name in {'mesh.ngon_merge', 'mesh.ngon_transfer_normal'}:
        for face in bm.faces:
            face.select_set(True)
    elif name == 'mesh.ngon_make_planar':
        bm.faces.active.select_set(True)
    elif name == 'mesh.ngon_simplify':
        tool.vertices = 4
    else:
        bm.verts[4 if name != 'mesh.move_keep_normals' else 0].select_set(True)
    ctx = NS(area=area,window_manager=wm,edit_object=obj)
    def state():
        index_mesh(bm)
        return ([(tuple(v.co),v.select) for v in bm.verts],
                [tuple(v.index for v in f.verts) for f in bm.faces],getattr(bm.faces.active,'index',None))
    before = state()
    if name in {'mesh.ngon_merge', 'mesh.ngon_transfer_normal', 'mesh.ngon_make_planar',
                'mesh.ngon_dissolve_edge', 'mesh.ngon_dissolve_vertex'}:
        assert tool.invoke(ctx, start) == {'FINISHED'}
        assert state() != before and getattr(tool, 'snapshot', None) is None
        print(name, 'immediate execution passed')
        bpy.ops.object.mode_set(mode='OBJECT')
        continue
    for confirm in (False, True):
        assert tool.invoke(ctx,start) == {'RUNNING_MODAL'}
        if hasattr(tool,'distance'):
            tool.modal(ctx,NS(type='MOUSEMOVE',mouse_x=20,shift=False))
        else:
            if hasattr(tool,'mode'):
                tool.mode = 'ACTIVE'
            assert tool.check(ctx)
        assert tool.preview_valid, (name,tool.preview_error)
        after = state()
        assert after != before, name
        if confirm:
            assert tool.execute(ctx) == {'FINISHED'} and state() == after
        else:
            tool.cancel(ctx)
            assert state() == before, name
    if name == 'mesh.vertex_rip_merge_keep_normals':
        ops.select_all(action='DESELECT')
        pair = sorted(bm.verts, key=lambda v: -v.co.z)[:2]
        for v in sorted(pair, key=lambda v: -v.co.xy.length):
            v.select_set(True)
            bm.select_history.add(v)
        original = state()
        dest = tuple(bm.select_history.active.co)
        assert tool.invoke(ctx, NS(ctrl=True)) == {'RUNNING_MODAL'}
        assert tool.mode == 'MERGE' and tool.snapshot is None
        for key in ('ESC', 'LEFTMOUSE'):
            assert tool.invoke(ctx, start) == {'RUNNING_MODAL'}
            assert tool.preview_valid and len(bm.verts) == 5
            tool.modal(ctx, NS(type='M', value='PRESS'))
            assert tool.mode == 'MERGE'
            result = tool.modal(ctx, NS(type=key, value='PRESS'))
            assert tuple(bm.select_history.active.co) == dest
            if key == 'ESC':
                assert result == {'CANCELLED'} and state() == original
            else:
                assert result == {'FINISHED'} and len(bm.verts) == 5
    print(name, 'preview passed')
    bpy.ops.object.mode_set(mode='OBJECT')
# Sweep one pixel either side of an edge-on face's projected normal.
for cls in addon.classes:
    if getattr(cls, 'bl_idname', '') not in {'mesh.ngon_rotate', 'mesh.ngon_rotate_topology'}:
        continue
    tool = type('Tool', cls.__bases__[:-1], {})()
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2)
    bm.normal_update()
    tool.face = max(bm.faces, key=lambda f: f.normal.x)
    tool.capture_geometry()
    tool.axis_name, tool.use_center = 'D', True
    tool.origin, tool.to_local = Vector((0, 0)), Matrix.Identity(3)
    def tilt(x, y):
        tool.handle_motion(NS(type='MOUSEMOVE', mouse_x=x, mouse_y=y, shift=False))
        return tool.target(tool.face)
    first = tilt(220, -1)
    assert 0 < tool.angle < .02
    assert tilt(220, 0).normal == (1, 0, 0)
    assert (Vector(first.normal) - Vector(tilt(220, 1).normal)).length < .04
    tilt(0, 220)
    assert abs(tool.angle - atan(1)) < 1e-6
    for v in tool.face.verts:
        v.co.x += .25
    assert tilt(220, -1) == first
    tilt(0, 110)
    before = tool.angle
    assert not tool.handle_motion(NS(type='LEFT_SHIFT', value='PRESS'))
    assert tool.angle == before
    tool.handle_motion(NS(type='MOUSEMOVE', mouse_x=0, mouse_y=130, shift=True))
    assert abs(tool.angle - atan(112/220)) < 1e-6
    tilt(0, 130)
    assert abs(tool.angle - atan(112/220)) < 1e-6
    key = NS(type='Y', value='PRESS', mouse_x=0, mouse_y=130, shift=False)
    tool.handle_motion(key)
    assert tool.axis_name == 'Y'
    tool.handle_motion(key)
    assert tool.axis_name == 'D' and abs(tool.angle - atan(112/220)) < 1e-6
    tool.handle_motion(key)
    tool.handle_motion(NS(type='MOUSEMOVE', mouse_x=0, mouse_y=230, shift=True))
    key.mouse_y = 230
    tool.handle_motion(key)
    assert tool.axis_name == 'D' and abs(tool.angle - atan(122/220)) < 1e-6
    bm.free()
    print(cls.bl_idname, 'stable tilt passed')
# Drag a single corner beyond the opposite end of its vertical edge.
bpy.ops.mesh.primitive_cube_add()
bpy.ops.object.mode_set(mode='EDIT')
ops.select_mode(type='VERT')
ops.select_all(action='DESELECT')
obj = bpy.context.edit_object
bm = bmesh.from_edit_mesh(obj.data)
index_mesh(bm)
bm.faces.active = max(bm.faces, key=lambda f: f.normal.z)
bm.faces.active.verts[0].select_set(True)
messages = []
ctx = NS(area=NS(type='VIEW_3D', header_text_set=messages.append,
                 tag_redraw=lambda: None), window_manager=wm, edit_object=obj)
cls = addon.operators.vertex_slide.VertexSlide
for confirm in (False, True):
    tool = type('Slide', cls.__bases__[:-1], {'distance': 0., 'apply_edit': cls.apply_edit})()
    assert tool.invoke(ctx, start) == {'RUNNING_MODAL'}
    def drag(x):
        tool.modal(ctx, NS(type='MOUSEMOVE', mouse_x=x, shift=False))
    drag(-250)
    assert tool.preview_valid and -2 < tool.distance < -1.99, messages[-1]
    assert '(limit)' in messages[-1]
    drag(-50)
    assert abs(tool.distance + .5) < 1e-6
    assert '(limit)' not in messages[-1]
    drag(0)
    assert len(bm.faces) == 6 and all(abs(v.co.z) == 1 for v in bm.verts)
    drag(-250)
    key = 'RET' if confirm else 'ESC'
    result = tool.modal(ctx, NS(type=key, value='PRESS'))
    assert result == ({'FINISHED'} if confirm else {'CANCELLED'})
    assert len(bm.faces) == (7 if confirm else 6)
    assert sum(v.select for v in bm.verts) == 1
print("Corner slide clamp, backtrack, cancel and confirm passed")
# Opposing caps meet far outside the travel limit. A numerically
# unresolved snap point must not prevent moving the side panel.
from ngon_low_poly.operators.face_rotate_topology import RotationSession, rim_contacts
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2)
for v in bm.verts:
    if v.co.z > 0:
        v.co.z += v.co.x * 5e-7
bm.normal_update()
index_mesh(bm)
active = max(bm.faces, key=lambda f: f.normal.x)
session = RotationSession(bm, active)
assert not list(rim_contacts(active, session.planes))
assert session.translate(.1)
bm.free()
# Sweep a raised inset through a single-corner and a two-corner lock.
from ngon_low_poly.operators.face_rotate import FaceRotationDrag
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

# Pull each corner and edge through the inset height. Blender's choice
# of implicit quad diagonal must not change which side can be repaired.
from ngon_low_poly.geometry.grab import commit_grab
from ngon_low_poly.geometry.constraints import warped
for vertex in (True, False):
    for item in (top.verts if vertex else top.edges):
        item.select_set(True)
        trial = bm.copy()
        item.select_set(False)
        index_mesh(trial)
        delta = Vector((.01, .01, -.27))
        expected = [v.co + delta for v in trial.verts if v.select]
        assert commit_grab(trial, 'FREE', delta, 0, True, vertex=vertex, weld=False)
        assert len(trial.faces) == len(bm.faces) + (3 if vertex else 2)
        assert not any(warped(f) for f in trial.faces)
        assert all(any(v.select and (v.co-p).length < 1e-6 for v in trial.verts)
                   for p in expected)
        trial.free()
bm.free()
print("Raised inset pivot sweeps passed")
addon.unregister()
