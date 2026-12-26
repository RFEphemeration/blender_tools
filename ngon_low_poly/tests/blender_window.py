"""Run ONLY in a disposable factory-startup process with --enable-event-simulate."""
import bpy
import sys
from pathlib import Path
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon

def scenario():
    addon.register()
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'UI')
    with bpy.context.temp_override(window=window,area=area):
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='FACE')
        bpy.ops.mesh.select_all(action='DESELECT')
        import bmesh
        bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
        face = max(bm.faces,key=lambda f:f.normal.z)
        face.select_set(True)
        bm.faces.active = face
        area.spaces.active.show_region_ui = True
        area.tag_redraw()
    yield
    region.active_panel_category = 'Planar Modeling'
    area.tag_redraw()
    yield
    print("Category",region.active_panel_category,flush=True)
    assert region.active_panel_category == 'Planar Modeling'
    from ngon_low_poly.ui import status
    assert (6, 0) in status._cached.values(), status._cached
    vertex = next(iter(bm.verts))
    vertex.co.z += .3
    bm.normal_update()
    bmesh.update_edit_mesh(bpy.context.edit_object.data)
    yield
    assert (6, 1) in status._cached.values(), status._cached
    vertex.co.z -= .3
    bm.normal_update()
    bmesh.update_edit_mesh(bpy.context.edit_object.data)
    yield
    assert (6, 0) in status._cached.values(), status._cached
    print("Status redraw passed",flush=True)
    def send(key, value='PRESS', dx=0):
        window.event_simulate(type=key,value=value,x=area.x+area.width//2+dx,y=area.y+area.height//2)
    send('MOUSEMOVE','NOTHING')
    yield
    send('G')
    yield
    send('MOUSEMOVE','NOTHING',40)
    yield
    print('Modal', [o.bl_idname for o in window.modal_operators],flush=True)
    assert any('ngon_translate_topology' in o.bl_idname for o in window.modal_operators)
    send('ESC')
    yield
    assert len(bm.verts) == 8
    viewport = next(r for r in area.regions if r.type == 'WINDOW')
    def brush():
        with bpy.context.temp_override(window=window,area=area,region=viewport):
            bpy.context.window_manager.ngon_brush.radius = 24
            assert bpy.ops.mesh.ngon_brush('INVOKE_DEFAULT', variation=True) == {'RUNNING_MODAL'}
    def coords():
        return sorted(tuple(v.co) for v in bm.verts)
    original = coords()
    cube = {v: v.co.copy() for v in bm.verts}
    with bpy.context.temp_override(window=window,area=area,region=viewport):
        bpy.ops.mesh.select_mode(type='EDGE')
        bpy.ops.mesh.select_all(action='DESELECT')
        next(iter(bm.edges)).select_set(True)
    for finish in ('ESC', 'RET'):
        send('MOUSEMOVE','NOTHING')
        yield
        for step in range(3):
            send('G')
            send('G','RELEASE')
            yield
            assert coords() == original, step
            send('MOUSEMOVE','NOTHING',30*(step+1))
            yield
            assert coords() != original, step
        moved = sorted(tuple(v.co) for v in bm.verts if v.select)
        send(finish)
        yield
        assert not any('ngon_move_edge' in o.bl_idname for o in window.modal_operators)
        if finish == 'ESC':
            assert coords() == original
        else:
            from ngon_low_poly.geometry.constraints import warped
            assert moved == sorted(tuple(v.co) for v in bm.verts if v.select)
            assert not any(warped(f) for f in bm.faces)
    print('Edge G GG GGG passed',flush=True)
    for v, co in cube.items():
        v.co = co
    bm.normal_update()
    bmesh.update_edit_mesh(bpy.context.edit_object.data)
    send('MOUSEMOVE','NOTHING')
    yield
    with bpy.context.temp_override(window=window,area=area,region=viewport):
        bpy.ops.mesh.select_mode(type='FACE')
        bpy.ops.mesh.select_all(action='DESELECT')
        face.select_set(True)
    original = coords()
    brush()
    send('MOUSEMOVE','NOTHING')
    yield
    send('LEFTMOUSE')
    yield
    send('LEFTMOUSE','RELEASE')
    yield
    first = coords()
    print('Brush vertices',len(first),flush=True)
    assert first != original
    send('N')
    yield
    assert first != coords()
    send('LEFT_ARROW')
    yield
    assert first == coords()
    send('FIVE')
    send('WHEELUPMOUSE')
    yield
    assert first != coords()
    send('WHEELDOWNMOUSE')
    yield
    assert first == coords()
    send('TAB')
    yield
    assert original == coords()
    send('TAB')
    yield
    send('ESC')
    yield
    assert original == coords()
    brush()
    send('LEFTMOUSE')
    send('LEFTMOUSE','RELEASE')
    yield
    send('RET')
    yield
    assert first == coords()
    assert not any('ngon_brush' in op.bl_idname for op in window.modal_operators)
    for presses in (1, 2, 3):
        with bpy.context.temp_override(window=window,area=area,region=viewport):
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.delete(type='VERT')
            if presses == 2:
                bpy.ops.mesh.primitive_torus_add(major_segments=12, minor_segments=8)
            else:
                bpy.ops.mesh.primitive_cube_add()
            bpy.ops.mesh.select_mode(type='EDGE')
            bpy.ops.mesh.select_all(action='DESELECT')
            bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
            next(iter(bm.edges)).select_set(True)
        before = coords()
        send('MOUSEMOVE','NOTHING')
        yield
        for _ in range(presses):
            send('G')
            send('G','RELEASE')
            yield
        send('MOUSEMOVE','NOTHING',30)
        yield
        assert coords() != before
        preview = sorted(tuple(v.co) for v in bm.verts if v.select)
        send('LEFTMOUSE',dx=30)
        send('LEFTMOUSE','RELEASE',dx=30)
        yield
        assert not any('ngon_move_edge' in o.bl_idname for o in window.modal_operators)
        assert coords() != before
        assert sorted(tuple(v.co) for v in bm.verts if v.select) == preview
        print('G'*presses, 'left click passed',flush=True)
    def normals():
        edit = bmesh.from_edit_mesh(bpy.context.edit_object.data)
        return [f.normal.copy() for f in edit.faces]

    with bpy.context.temp_override(window=window,area=area,region=viewport):
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.delete(type='VERT')
        bpy.ops.mesh.select_mode(type='FACE')
        bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
        a,b,c,d = [bm.verts.new(co) for co in ((0,0,0),(1,0,0),(1,1,0),(0,1,.5))]
        first = bm.faces.new((a,b,c))
        second = bm.faces.new((a,c,d))
        for f in (first, second):
            f.select_set(True)
        bm.faces.active = first
        bm.normal_update()
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        before = normals()
        expected = (before[0]+before[1]).normalized()
        bpy.ops.ed.undo_push(message="Before transfer")
        assert bpy.ops.mesh.ngon_transfer_normal('INVOKE_DEFAULT', True, mode='ACTIVE') == {'FINISHED'}
    yield
    assert all(n.z > .99999 for n in normals())
    with bpy.context.temp_override(window=window,area=area,region=viewport):
        last = bpy.context.window_manager.operators[-1]
        assert last.bl_idname == 'MESH_OT_ngon_transfer_normal', last.bl_idname
        last.properties.mode = 'AVERAGE'
        bpy.ops.ed.undo_redo('EXEC_DEFAULT', True)
    yield
    assert len(normals()) == 2 and all((n-expected).length < 1e-5 for n in normals()), normals()
    with bpy.context.temp_override(window=window,area=area,region=viewport):
        bpy.ops.ed.undo()
    yield
    assert normals() == before, normals()
    send('M')
    send('M','RELEASE')
    yield
    assert len(normals()) == 1, normals()
    assert bpy.context.window_manager.operators[-1].bl_idname == 'MESH_OT_ngon_merge'
    with bpy.context.temp_override(window=window,area=area,region=viewport):
        bpy.ops.ed.undo()
    yield
    assert normals() == before
    print('Immediate edits and single-step undo passed',flush=True)
    print('Window test passed',flush=True)

steps = scenario()
def run():
    try:
        next(steps)
        return .4
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.context.preferences.view.show_splash = False
    bpy.ops.wm.quit_blender()
    return None

if '--enable-event-simulate' in sys.argv and '--factory-startup' in sys.argv:
    bpy.context.preferences.view.show_splash = False
    bpy.app.timers.register(run, first_interval=1)
