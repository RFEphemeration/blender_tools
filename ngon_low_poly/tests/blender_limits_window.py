"""Disposable factory window only. Exercise actual modal events and undo."""
import sys
import traceback
from pathlib import Path
import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon


def scenario():
    addon.register()
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')

    def override():
        return bpy.context.temp_override(window=window, area=area, region=region)

    def mesh():
        return bmesh.from_edit_mesh(window.view_layer.objects.active.data)

    def state():
        bm = mesh()
        return (sorted((tuple(v.co), v.select) for v in bm.verts),
                sorted((tuple(sorted(v.index for v in e.verts)), e.select) for e in bm.edges),
                sorted((tuple(v.index for v in f.verts), f.select, f == bm.faces.active)
                       for f in bm.faces))

    def send(key, dx=0, value='PRESS'):
        window.event_simulate(type=key, value='NOTHING' if key == 'MOUSEMOVE' else value,
                              x=region.x+region.width//2+dx, y=region.y+region.height//2)

    with override():
        bpy.ops.mesh.primitive_cone_add(vertices=4, radius1=1, radius2=0, rotation=(0,0,0))
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='FACE')
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = mesh()
        f = max(bm.faces, key=lambda f: -f.normal.y)
        f.select_set(True)
        bm.faces.active = f
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        bpy.ops.ed.undo_push(message='Pyramid')
    yield
    initial = state()
    for action in ('ESC', 'LEFTMOUSE'):
        with override():
            assert bpy.ops.mesh.ngon_rotate_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
        yield
        send('X')
        yield
        for dx, expected in [(32,6),(0,5),(-32,6)]:
            send('MOUSEMOVE', dx)
            yield
            count = sum(not v.hide for v in mesh().verts)
            assert count == expected, (dx,count)
        send(action, -32)
        yield
        if action == 'ESC':
            assert state() == initial
    result = state()
    assert len(result[0]) == 6
    with override():
        bpy.ops.ed.undo()
    yield
    assert state() == initial
    with override():
        bpy.ops.ed.redo()
    yield
    assert state() == result
    print('Split, backtrack, cancel, confirm, undo and redo passed', flush=True)


steps = scenario()


def run():
    try:
        next(steps)
        return .3
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


if '--enable-event-simulate' in sys.argv and '--factory-startup' in sys.argv:
    bpy.context.preferences.view.show_splash = False
    bpy.app.timers.register(run, first_interval=1)
