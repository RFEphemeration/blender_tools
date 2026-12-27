"""Disposable Blender UI regression. Requires --factory-startup --enable-event-simulate."""
import sys
import traceback
from pathlib import Path
import bpy
import bmesh
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon


def scenario():
    addon.register()
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')

    def context():
        return bpy.context.temp_override(window=window, area=area, region=region)

    def send(key, value='PRESS', x=None, y=None):
        window.event_simulate(type=key, value=value, x=x or region.x+region.width//2,
                              y=y or region.y+region.height//2)

    def active():
        return any('ngon_brush' in op.bl_idname for op in window.modal_operators)

    def state():
        with context():
            bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
            return (sorted(tuple(v.co) for v in bm.verts),
                    [sorted(tuple(sorted(tuple(v.co) for v in verts(item)))
                            for item in seq if item.hide)
                     for seq, verts in ((bm.verts, lambda v:[v]), (bm.edges, lambda e:e.verts),
                                        (bm.faces, lambda f:f.verts))])

    with context():
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.delete(type='VERT')
        bpy.ops.mesh.select_mode(type='FACE')
        mesh = bpy.context.edit_object.data
        bm = bmesh.from_edit_mesh(mesh)
        bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=2,
                              matrix=Matrix.Translation((0,0,1)))
        for f in bm.faces:
            f.hide_set(True)
        bmesh.ops.create_grid(bm, x_segments=16, y_segments=16, size=2)
        for f in bm.faces:
            if f.calc_center_median().x < -1:
                f.hide_set(True)
        max(bm.faces, key=lambda f: f.calc_center_median().x - f.calc_center_median().z).select_set(True)
        bmesh.update_edit_mesh(mesh)
        view = area.spaces.active.region_3d
        view.view_rotation = (1,0,0,0)
        view.view_perspective = 'ORTHO'
        view.view_distance = 5
        bpy.ops.ed.undo_push(message='Brush setup')
    yield
    send('MOUSEMOVE','NOTHING')
    yield

    def start(facets):
        with context():
            bpy.context.window_manager.ngon_brush.radius = 130
            assert bpy.ops.mesh.ngon_brush('INVOKE_DEFAULT',variation=facets) == {'RUNNING_MODAL'}

    before = state()
    for facets in (False, True):
        start(facets)
        yield
        send('LEFTMOUSE')
        yield
        assert active() and state() == before
        send('RIGHTMOUSE')
        send('RIGHTMOUSE','RELEASE')
        send('LEFTMOUSE','RELEASE')
        yield
        assert active() and state() == before
        send('LEFTMOUSE')
        send('LEFTMOUSE','RELEASE')
        yield
        after = state()
        assert after[0] != before[0] and after[1] == before[1]
        send('LEFTMOUSE')
        yield
        send('RIGHTMOUSE')
        send('LEFTMOUSE','RELEASE')
        send('RIGHTMOUSE','RELEASE')
        yield
        assert active() and state() == after
        x = region.x + region.width//2 + 150
        send('LEFTMOUSE', x=x)
        send('LEFTMOUSE','RELEASE', x=x)
        yield
        second = state()
        assert active() and second[0] != after[0] and second[1] == before[1]
        with context():
            bpy.ops.wm.tool_set_by_id(name='builtin.cursor')
        yield
        yield
        assert not active() and state() == second
        with context():
            bpy.ops.wm.tool_set_by_id(name='builtin.select_box')
            bpy.ops.ed.undo()
        yield
        assert state() == after
        with context():
            bpy.ops.ed.undo()
        yield
        assert state() == before
        print('Visibility and undo passed', facets, flush=True)
    # A native toolbar click must reach the cursor tool in one press.
    area.spaces.active.show_region_toolbar = True
    area.spaces.active.show_region_ui = True
    yield
    toolbar = next(r for r in area.regions if r.type == 'TOOLS')
    sidebar = next(r for r in area.regions if r.type == 'UI')
    header = next(r for r in area.regions if r.type == 'HEADER')

    def click(r, dx, dy):
        x,y = r.x+dx, r.y+r.height-dy
        send('MOUSEMOVE','NOTHING',x,y)
        send('LEFTMOUSE','PRESS',x,y)
        send('LEFTMOUSE','RELEASE',x,y)

    for r in (sidebar,header):
        start(False)
        yield
        click(r, r.width//2, r.height//2)
        yield
        assert not active() and state() == before
        send('ESC')
        yield
    start(True)
    yield
    click(toolbar, 20, 60)
    yield
    tool = window.workspace.tools.from_space_view3d_mode('EDIT_MESH')
    print('Toolbar',tool.idname, toolbar.width, flush=True)
    assert not active() and tool.idname == 'builtin.cursor' and state() == before
    send('MOUSEMOVE','NOTHING')
    yield
    start(False)
    with context():
        bpy.ops.wm.tool_set_by_id(name='builtin.select_box')
    yield
    yield
    assert not active()
    start(True)
    send('TAB')
    yield
    assert not active() and window.view_layer.objects.active.mode == 'OBJECT'
    print('Brush window passed',flush=True)


steps = scenario()
def run():
    try:
        next(steps)
        return .22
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
