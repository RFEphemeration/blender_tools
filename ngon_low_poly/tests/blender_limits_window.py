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

    from mathutils import Quaternion, Vector
    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add(rotation=(0, 1.57079633, 0))
        bpy.ops.object.mode_set(mode='EDIT')
        view = area.spaces.active.region_3d
        view.view_rotation = Quaternion()
        view.view_perspective = 'ORTHO'
    yield
    for kind, op in [('VERT', bpy.ops.mesh.ngon_move_vertex_topology),
                     ('EDGE', bpy.ops.mesh.ngon_move_edge_topology)]:
        with override():
            bpy.ops.mesh.select_mode(type=kind)
            bpy.ops.mesh.select_all(action='DESELECT')
            bm = mesh()
            item = next(iter(bm.verts if kind == 'VERT' else bm.edges))
            item.select_set(True)
            bmesh.update_edit_mesh(bpy.context.edit_object.data)
        original = state()
        send('MOUSEMOVE')
        yield
        with override():
            assert op('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
        yield
        for _ in range(3):
            send('G')
            send('G', value='RELEASE')
            yield
        send('Z')
        yield
        send('MOUSEMOVE', 18)
        yield
        if kind == 'VERT':
            start = next(p for p, selected in original[0] if selected)
            delta = next(v.co for v in mesh().verts if v.select) - Vector(start)
            assert delta.z > .01 and delta.xy.length < 1e-5, delta
        assert state() != original
        send('ESC')
        yield
        assert state() == original
        print(kind, 'grab cycle passed', flush=True)
        # Returning to zero must not run repair or consume an undo entry.
        previous = [o.as_pointer() for o in bpy.context.window_manager.operators]
        send('MOUSEMOVE')
        yield
        with override():
            assert op('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
        yield
        send('G')
        send('G', value='RELEASE')
        yield
        send('RET')
        yield
        assert state() == original
        assert [o.as_pointer() for o in bpy.context.window_manager.operators] == previous
        print(kind, 'zero slide left undo history unchanged', flush=True)

    # Snap near an endpoint, release the modifier, then confirm the weld.
    with override():
        bpy.ops.ed.undo_push(message="Selected edge")
    before_weld = state()
    send('MOUSEMOVE')
    yield
    with override():
        assert bpy.ops.mesh.ngon_move_edge_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    send('G')
    send('G', value='RELEASE')
    yield
    send('MOUSEMOVE', 193)
    yield
    def shortest():
        return min(e.calc_length() for e in mesh().edges)
    assert shortest() > .01
    send('LEFT_CTRL', 193)
    yield
    assert shortest() < 1e-6, shortest()
    send('LEFT_CTRL', 193, 'RELEASE')
    yield
    assert shortest() > .01
    send('LEFT_CTRL', 193)
    yield
    send('LEFTMOUSE', 193)
    yield
    send('LEFT_CTRL', 193, 'RELEASE')
    yield
    assert len(mesh().verts) == 6 and shortest() > .01
    after_weld = state()
    # Compare element identities within one BMesh wrapper, especially
    # after undo has replaced the underlying edit mesh.
    current = mesh()
    selected, = [e for e in current.edges if e.select]
    assert current.select_history.active == selected
    with override():
        bpy.ops.ed.undo()
    yield
    assert state() == before_weld
    with override():
        bpy.ops.ed.redo()
    yield
    assert state() == after_weld
    current = mesh()
    selected, = [e for e in current.edges if e.select]
    assert current.select_history.active == selected
    print('Slide snap release, weld, undo and redo passed', flush=True)

    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='VERT')
        bpy.ops.mesh.select_all(action='DESELECT')
        next(iter(mesh().verts)).select_set(True)
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
    send('MOUSEMOVE')
    yield
    original = state()
    with override():
        assert bpy.ops.mesh.ngon_slide_cut('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    send('MOUSEMOVE', 243)
    yield
    assert sum(not v.hide for v in mesh().verts) == 10
    send('LEFT_CTRL', 243)
    yield
    assert sum(not v.hide for v in mesh().verts) == 7
    send('LEFT_CTRL', 243, 'RELEASE')
    yield
    assert sum(not v.hide for v in mesh().verts) == 10
    send('ESC')
    yield
    assert state() == original
    print('Cut snap release and cancel passed', flush=True)

    send('MOUSEMOVE')
    yield
    with override():
        assert bpy.ops.mesh.ngon_slide_cut('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    send('MOUSEMOVE', 200)
    yield
    send('LEFTMOUSE', 200)
    yield
    with override():
        bpy.ops.mesh.select_mode(type='FACE')
    send('MOUSEMOVE')
    yield
    assert len(mesh().verts) == 10
    with override():
        assert bpy.ops.mesh.ngon_translate_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    send('MOUSEMOVE', -17)
    yield
    send('LEFT_CTRL', -17)
    yield
    assert sum(not v.hide for v in mesh().verts) == 7
    send('LEFTMOUSE', -17)
    yield
    assert len(mesh().verts) == 7
    print('Translate snapped through three simultaneous vertex contacts', flush=True)
    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='VERT')
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = mesh()
        corner = max(bm.verts, key=lambda v: sum(v.co))
        corner.select_set(True)
        bm.select_history.add(corner)
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        bpy.ops.ed.undo_push(message='Free grab corner')
    yield
    initial = state()
    dx = -round(4.5 * view.perspective_matrix[0][0] * region.width / 2)
    for action in ('ESC', 'LEFTMOUSE'):
        send('MOUSEMOVE')
        yield
        with override():
            assert bpy.ops.mesh.ngon_move_vertex_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
        yield
        for key in ('G', 'G', 'X'):
            send(key)
            send(key, value='RELEASE')
            yield
        send('MOUSEMOVE', dx)
        yield
        assert next(v.co.x for v in mesh().verts if v.select) < -2
        send('LEFTMOUSE', dx)
        send('LEFTMOUSE', dx, value='RELEASE')
        yield
        x = next(v.co.x for v in mesh().verts if v.select)
        assert -1 < x < -.99, x
        send(action, dx)
        yield
        if action == 'ESC':
            assert state() == initial
    result = state()
    assert result != initial
    with override():
        bpy.ops.ed.undo()
    yield
    assert state() == initial
    with override():
        bpy.ops.ed.redo()
    yield
    assert state() == result
    print('Free limit cancel, confirm, undo and redo passed', flush=True)
    # A fixed-topology grab may be geometrically valid with residual warp.
    # The warning must leave one normal Blender undo step.
    from ngon_low_poly.geometry.constraints import warped
    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='VERT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.subdivide(number_cuts=1)
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = mesh()
        corner = max(bm.verts, key=lambda v: sum(v.co))
        corner.select_set(True)
        bm.select_history.add(corner)
        min(bm.verts, key=lambda v: sum(v.co)).co.z += .02
        bm.normal_update()
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        bpy.ops.ed.undo_push(message='Warped opposite corner')
    yield
    initial = state()
    existing = sum(warped(f) for f in mesh().faces)
    assert existing > 0
    with override():
        assert bpy.ops.mesh.ngon_move_vertex('EXEC_DEFAULT', True, grab_mode='FREE',
                                             offset=(.1,.05,.12)) == {'FINISHED'}
    yield
    result = state()
    assert sum(warped(f) for f in mesh().faces) == existing + 3
    with override():
        bpy.ops.ed.undo()
    yield
    assert state() == initial
    with override():
        bpy.ops.ed.redo()
    yield
    assert state() == result
    print('Warp warning undo and redo passed', flush=True)
    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='FACE')
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = mesh()
        top = max(bm.faces, key=lambda f: f.normal.z)
        top.select_set(True)
        bm.faces.active = top
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        bpy.ops.ed.undo_push(message='Numeric panel')
    yield
    initial = state()

    def type_keys(*keys):
        for key in keys:
            send(key)
            send(key, value='RELEASE')

    with override():
        assert bpy.ops.mesh.ngon_translate('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    type_keys('MINUS', 'THREE', 'RET')
    yield
    assert mesh().faces.active.calc_center_median().z < -.99
    type_keys('BACK_SPACE', 'PERIOD', 'TWO', 'NUMPAD_5')
    yield
    assert abs(mesh().faces.active.calc_center_median().z - .75) < 1e-5
    send('ESC')
    yield
    assert state() == initial
    with override():
        assert bpy.ops.mesh.ngon_rotate_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    type_keys('X', 'ONE', 'FIVE', 'Y')
    yield
    n = mesh().faces.active.normal
    assert abs(n.x - .258819) < 1e-5 and abs(n.y) < 1e-5, n
    type_keys('NUMPAD_ENTER')
    yield
    result = state()
    with override():
        bpy.ops.ed.undo()
    yield
    assert state() == initial
    with override():
        bpy.ops.ed.redo()
    yield
    assert state() == result
    print('Numeric limit, edit, cancel, axis switch, confirm and undo passed', flush=True)
    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='VERT')
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = mesh()
        v = max(bm.verts, key=lambda v: sum(v.co))
        v.select_set(True)
        bm.select_history.add(v)
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        bpy.ops.ed.undo_push(message='Typed grab')
    yield
    initial = state()
    send('MOUSEMOVE')
    yield
    with override():
        assert bpy.ops.mesh.ngon_move_vertex_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    type_keys('X', 'PERIOD', 'TWO', 'FIVE')
    yield
    assert abs(v.co.x - 1.25) < 1e-5
    type_keys('G')
    send('MOUSEMOVE', -40)
    yield
    type_keys('PERIOD', 'FIVE')
    yield
    assert abs(v.co.x) < 1e-5, v.co
    type_keys('G', 'X', 'MINUS', 'FIVE', 'RET')
    yield
    assert v.co.x < -3, v.co
    type_keys('BACK_SPACE', 'PERIOD', 'TWO', 'Y')
    yield
    assert (v.co - Vector((1, .8, 1))).length < 1e-5
    type_keys('RET')
    yield
    result = state()
    assert result != initial
    with override():
        bpy.ops.ed.undo()
    yield
    assert state() == initial
    with override():
        bpy.ops.ed.redo()
    yield
    assert state() == result
    print('Numeric G, GG, GGG, correction, undo and redo passed', flush=True)
    # A triangulated base forces a general solve on this raised inset.
    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='FACE')
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = mesh()
        panel = max(bm.faces, key=lambda f: f.normal.z)
        bmesh.ops.inset_individual(bm, faces=[panel], thickness=.3, depth=.2)
        bmesh.ops.triangulate(bm, faces=[min(bm.faces, key=lambda f: f.normal.z)])
        bm.faces.index_update()
        panel_id = panel.index
        face_layer = bm.faces.layers.int.new("panel_id")
        for i, face in enumerate(bm.faces):
            face[face_layer] = i + 1
        bm.faces.ensure_lookup_table()
        panel = bm.faces[panel_id]
        bm.faces.active = panel
        panel.select_set(True)
        bm.select_history.add(panel)
        layer = bm.edges.layers.int.new("planar_test")
        for i, edge in enumerate(bm.edges):
            edge[layer] = i + 1
        bm.normal_update()
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        bpy.ops.ed.undo_push(message='Raised inset')
    yield

    def panel_state():
        current = mesh()
        layer = current.edges.layers.int['planar_test']
        tags = sorted((e[layer], sorted(tuple(v.co) for v in e.verts)) for e in current.edges)
        face_layer = current.faces.layers.int['panel_id']
        face_ids = sorted((f[face_layer], sorted(tuple(v.co) for v in f.verts)) for f in current.faces)
        return state(), tags, face_ids, current.select_history.active == current.faces.active

    def base_data():
        current = mesh()
        edge_layer = current.edges.layers.int['planar_test']
        face_layer = current.faces.layers.int['panel_id']
        base = [f for f in current.faces if not f.hide and all(v.co.z < -.99 for v in f.verts)]
        return sorted((f[face_layer], sorted(e[edge_layer] for e in f.edges)) for f in base)

    base = base_data()
    assert len(base) == 2
    initial = panel_state()
    for action in ('ESC', 'RET'):
        send('MOUSEMOVE')
        yield
        with override():
            assert bpy.ops.mesh.ngon_translate_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
        yield
        send('MOUSEMOVE', 4)
        yield
        shown = mesh().faces.active
        height = shown.calc_center_median().z
        send('MOUSEMOVE', 9)
        yield
        assert shown.is_valid and shown == mesh().faces.active
        assert shown.calc_center_median().z > height
        for x in (-45, 6):
            send('MOUSEMOVE', x)
            yield
            assert base_data() == base
            assert sum(not f.hide for f in mesh().faces) == (7 if x < 0 else 11)
            assert mesh().faces.active.select and not mesh().faces.active.hide
        send(action, 6)
        yield
        if action == 'ESC':
            assert panel_state() == initial
    result = panel_state()
    assert result != initial and result[-1]
    assert [i for i, _ in result[1]] == [i for i, _ in initial[1]]
    with override():
        bpy.ops.ed.undo()
    yield
    assert panel_state() == initial
    with override():
        bpy.ops.ed.redo()
    yield
    assert panel_state() == result
    print('Reused panel attributes, selection, cancel, undo and redo passed', flush=True)
    send('MOUSEMOVE')
    yield
    with override():
        assert bpy.ops.mesh.ngon_translate_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    send('MOUSEMOVE', 3)
    yield
    send('MOUSEMOVE', -55)
    yield
    assert base_data() == base
    send('LEFTMOUSE', -55)
    yield
    clipped = panel_state()
    assert len(mesh().faces) == 7 and clipped[-1] and base_data() == base
    with override():
        bpy.ops.ed.undo()
    yield
    assert panel_state() == result
    with override():
        bpy.ops.ed.redo()
    yield
    assert panel_state() == clipped
    print('Clipped panel attributes and history passed', flush=True)
    # Inspect Simplify from another angle before deciding. A modal
    # viewport navigation gesture must not consume the owner's undo.
    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.context.tool_settings.mesh_select_mode = (True, True, True)
        bpy.ops.ed.undo_push(message="Inspect sphere")
    yield
    for action in ('ESC', 'LEFTMOUSE'):
        send('MOUSEMOVE')
        yield
        with override():
            assert bpy.ops.mesh.ngon_simplify('INVOKE_DEFAULT', True, vertices=38) == {'RUNNING_MODAL'}
        yield
        assert len(mesh().verts) == 38
        view = area.spaces.active.region_3d
        start = view.view_rotation.copy()
        send('MIDDLEMOUSE')
        yield
        send('MOUSEMOVE', 80)
        yield
        send('MIDDLEMOUSE', 80, 'RELEASE')
        yield
        assert start != view.view_rotation and len(mesh().verts) == 38
        send(action, 80)
        yield
        assert len(mesh().verts) == (42 if action == 'ESC' else 38)
        assert mesh().select_mode == {'VERT', 'EDGE', 'FACE'}
    with override():
        bpy.ops.ed.undo()
    yield
    assert len(mesh().verts) == 42
    from ngon_low_poly.operators import edge_grab
    drawn = []
    original_draw = edge_grab.draw_plane

    def record_plane(target, outline, triangles, color):
        original_draw(target, outline, triangles, color)
        if target == bpy.context.region:
            drawn.append((outline, color))

    edge_grab.draw_plane = record_plane
    with override():
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add(rotation=(0, 0, .35))
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='VERT')
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = mesh()
        top = max(bm.faces, key=lambda f: f.normal.z)
        bm.faces.active = top
        max(top.verts, key=lambda v: v.co.x + v.co.y).select_set(True)
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        view.view_rotation = Quaternion()
        view.view_location = Vector()
        view.view_perspective = 'ORTHO'
        view.view_distance = 10
    yield
    send('MOUSEMOVE')
    yield
    with override():
        assert bpy.ops.mesh.ngon_move_vertex_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
    yield
    send('LEFT_ALT')
    yield
    outline, color = drawn[-1]
    assert color[2] > color[0] and all(abs(p.z-1) < 1e-5 for p in outline)
    send('LEFT_ALT', value='RELEASE')
    yield
    drawn.clear()
    send('MOUSEMOVE', region.width//3)
    yield
    assert not drawn
    send('LEFT_ALT', region.width//3)
    yield
    assert drawn[-1][1][0] > drawn[-1][1][2]
    send('ESC')
    yield
    drawn.clear()
    area.tag_redraw()
    yield
    assert not drawn
    edge_grab.draw_plane = original_draw
    print('Direct, fallback and removed plane highlights passed', flush=True)
    send('LEFT_ALT', value='RELEASE')
    yield
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    with override():
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='FACE')
        bpy.ops.mesh.select_all(action='DESELECT')
        view = area.spaces.active.region_3d
        view.view_rotation = Quaternion()
        view.view_perspective = 'ORTHO'
        view.view_location = Vector()
        bm = mesh()
        for face in bm.faces:
            if face.normal.x > .9 or face.normal.y > .9:
                face.select_set(True)
                bm.faces.active = face
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        bpy.ops.ed.undo_push(message="Two faces")
    yield
    before = state()
    def pointer(key, x, y, value='PRESS'):
        p = location_3d_to_region_2d(region, view, Vector((x,y,1)))
        window.event_simulate(type=key, value='NOTHING' if key=='MOUSEMOVE' else value,
                              x=region.x+round(p.x), y=region.y+round(p.y))
    for kind in ('rail','plane','rotate'):
        for action in ('ESC','LEFTMOUSE'):
            y = -1 if kind == 'rail' else 0
            pointer('MOUSEMOVE',0,y)
            yield
            with override():
                tool = bpy.ops.mesh.ngon_rotate_topology if kind == 'rotate' else bpy.ops.mesh.ngon_translate_topology
                assert tool('INVOKE_DEFAULT',True)=={'RUNNING_MODAL'}
            yield
            if kind == 'rotate':
                send('Z')
                yield
                send('FIVE')
                yield
            else:
                pointer('LEFT_ALT',0,y)
                yield
                pointer('MOUSEMOVE',.1,y+.08)
                yield
                for v in mesh().verts:
                    if v.select:
                        assert abs(abs(v.co.z)-1) < 1e-5
                        if kind == 'rail':
                            assert abs(abs(v.co.y)-1) < .001
                        else:
                            assert abs(abs(v.co.y)-1) > .01
            assert state() != before, kind
            send(action)
            yield
            if kind != 'rotate':
                send('LEFT_ALT',value='RELEASE')
                yield
            if action == 'ESC':
                assert state() == before, kind
            else:
                assert state() != before and sum(f.select for f in mesh().faces)==2
                after = state()
                with override():
                    bpy.ops.ed.undo()
                yield
                assert state()==before,kind
                with override():
                    bpy.ops.ed.redo()
                yield
                assert state() == after, kind
                with override():
                    bpy.ops.ed.undo()
                yield
        print('Face group',kind,'passed',flush=True)

    with override():
        if bpy.context.mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.mesh.primitive_cone_add(vertices=4, radius1=1, radius2=0)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='FACE')
        bpy.ops.mesh.select_all(action='DESELECT')
        view = area.spaces.active.region_3d
        view.view_rotation = Quaternion()
        view.view_perspective = 'ORTHO'
        view.view_location = Vector()
        bm = mesh()
        sides = [f for f in bm.faces if len(f.verts) == 3]
        sides[0].select_set(True)
        sides[1].select_set(True)
        bm.faces.active = sides[0]
        bmesh.update_edit_mesh(bpy.context.edit_object.data)
        area.spaces.active.show_region_ui = True
        area.tag_redraw()
    yield
    next(r for r in area.regions if r.type == 'UI').active_panel_category = 'Planar Modeling'
    area.tag_redraw()
    yield
    before = state()
    send('MOUSEMOVE')
    yield
    send('V')
    yield
    assert any('vertex_rip_merge_keep_normals' in op.bl_idname for op in window.modal_operators)
    send('MOUSEMOVE', 10)
    yield
    assert len(mesh().verts) == 6
    send('ESC')
    yield
    assert state() == before
    print("Rip from active face and cancel passed", flush=True)
    # A vertical edge shares one endpoint with the top panel. After a
    # diagonal split, the far triangle shares neither endpoint.
    from mathutils import Euler
    highlights = []
    draw = edge_grab.draw_plane

    def record_reference(target, outline, triangles, color):
        draw(target, outline, triangles, color)
        if target == bpy.context.region:
            highlights.append((outline, color))

    edge_grab.draw_plane = record_reference
    for split in (False, True):
        with override():
            if bpy.context.mode == 'EDIT_MESH':
                bpy.ops.object.mode_set(mode='OBJECT')
            bpy.ops.mesh.primitive_cube_add()
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_mode(type='EDGE')
            bpy.ops.mesh.select_all(action='DESELECT')
            view = area.spaces.active.region_3d
            view.view_rotation = Euler((.42, .26, .1)).to_quaternion()
            view.view_perspective = 'PERSP'
            view.view_location = Vector()
            view.view_distance = 8
            bm = mesh()
            top = max(bm.faces, key=lambda f: f.normal.z)
            if split:
                diagonal = [v for v in top.verts if v.co.x != v.co.y]
                bmesh.utils.face_split(top, *diagonal)
            edge = max(bm.edges, key=lambda e: sum(v.co.x+v.co.y for v in e.verts))
            edge.select_set(True)
            bm.normal_update()
            bm.faces.index_update()
            bmesh.update_edit_mesh(bpy.context.edit_object.data)
        yield
        for side in (-1, 1):
            point = location_3d_to_region_2d(region, view, Vector((side*.45, side*.45, 1)))
            x, y = region.x+round(point.x), region.y+round(point.y)
            window.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x-10, y=y)
            yield
            with override():
                assert bpy.ops.mesh.ngon_move_edge_topology('INVOKE_DEFAULT', True) == {'RUNNING_MODAL'}
            yield
            window.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
            yield
            highlights.clear()
            window.event_simulate(type='LEFT_ALT', value='PRESS', x=x, y=y)
            yield
            outline, color = highlights[-1]
            assert color[2] > color[0] and all(abs(p.z-1) < 1e-5 for p in outline)
            assert len(outline) == (3 if split else 4)
            if split:
                assert sum(p.x for p in outline)*side > 0
            window.event_simulate(type='ESC', value='PRESS', x=x, y=y)
            yield
            window.event_simulate(type='LEFT_ALT', value='RELEASE', x=x, y=y)
            yield
    edge_grab.draw_plane = draw
    print('Full panel and both split references passed', flush=True)
    print('Window limits test passed', flush=True)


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
