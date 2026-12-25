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
    print('Window test passed',flush=True)

steps = scenario()
def run():
    try:
        next(steps)
        return .65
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
