"""Drive preview callbacks on real Blender edit data with a headless UI adapter."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import bpy
import bmesh
from mathutils import Matrix, Vector
from math import pi

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh

addon.register()
ops = bpy.ops.mesh
area = NS(type='VIEW_3D', as_pointer=lambda: 123, header_text_set=lambda text: None, tag_redraw=lambda: None)
wm = NS(ngon_adaptive=True, invoke_props_dialog=lambda op, width=300, **kw: {'RUNNING_MODAL'},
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
    if name == 'mesh.ngon_simplify':
        bpy.context.tool_settings.mesh_select_mode = (True, True, True)
    modes = bm.select_mode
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
        if name == 'mesh.vertex_rip_merge_keep_normals':
            for key in ('PERIOD', 'ONE'):
                tool.modal(ctx, NS(type=key, value='PRESS'))
            assert abs(tool.distance - .1) < 1e-6
        elif hasattr(tool,'distance'):
            tool.modal(ctx,NS(type='MOUSEMOVE',mouse_x=20,shift=False))
        else:
            if hasattr(tool,'mode'):
                tool.mode = 'ACTIVE'
            assert tool.check(ctx)
        if name == 'mesh.ngon_simplify':
            assert tool.preview_valid
            for key in ('MIDDLEMOUSE', 'WHEELUPMOUSE'):
                assert tool.modal(ctx, NS(type=key)) == {'PASS_THROUGH'}
            assert bm.select_mode == modes
        assert tool.preview_valid, (name,tool.preview_error)
        after = state()
        assert after != before, name
        if confirm:
            result = (tool.modal(ctx, NS(type='RET', value='PRESS'))
                      if name == 'mesh.ngon_simplify' else tool.execute(ctx))
            assert result == {'FINISHED'} and state() == after
        else:
            tool.cancel(ctx)
            assert state() == before, name
        assert bm.select_mode == modes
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
    assert abs(tool.angle - pi/4) < .001
    tilt(1000, 0)
    assert abs(tool.angle - pi) < 1e-6
    assert (Vector(first.normal) - Vector(tilt(220, 1).normal)).length < .04
    tilt(0, 220)
    assert abs(tool.angle - pi/4) < 1e-6
    for v in tool.face.verts:
        v.co.x += .25
    assert tilt(220, -1) == first
    tilt(0, 110)
    before = tool.angle
    assert not tool.handle_motion(NS(type='LEFT_SHIFT', value='PRESS'))
    assert tool.angle == before
    tool.handle_motion(NS(type='MOUSEMOVE', mouse_x=0, mouse_y=130, shift=True))
    assert abs(tool.angle - pi*112/880) < 1e-6
    tilt(0, 130)
    assert abs(tool.angle - pi*112/880) < 1e-6
    key = NS(type='Y', value='PRESS', mouse_x=0, mouse_y=130, shift=False)
    tool.handle_motion(key)
    assert tool.axis_name == 'Y'
    tool.handle_motion(key)
    assert tool.axis_name == 'D' and abs(tool.angle - pi*112/880) < 1e-6
    tool.handle_motion(key)
    tool.handle_motion(NS(type='MOUSEMOVE', mouse_x=0, mouse_y=230, shift=True))
    key.mouse_y = 230
    tool.handle_motion(key)
    assert tool.axis_name == 'D' and abs(tool.angle - pi*122/880) < 1e-6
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
    def type_keys(*keys):
        for key in keys:
            tool.modal(ctx, NS(type=key, value='PRESS'))
    type_keys('MINUS', 'THREE')
    assert not tool.preview_valid and 'Outside travel' in messages[-1]
    assert tool.modal(ctx, NS(type='RET', value='PRESS')) == {'RUNNING_MODAL'}
    type_keys('BACK_SPACE', 'PERIOD', 'FIVE')
    assert tool.preview_valid and tool.distance == -.5
    drag(-100)
    assert tool.distance == -.5
    type_keys('BACK_SPACE', 'BACK_SPACE', 'BACK_SPACE')
    assert abs(tool.distance + 1) < 1e-6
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
addon.unregister()
