"""Exercise registered grab commands with no active face."""
import sys
from pathlib import Path
import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate

addon.register()
ops = bpy.ops.mesh


def check_plane_pick():
    from types import SimpleNamespace
    from mathutils import Matrix
    from ngon_low_poly.operators.edge_grab import PlanePicker

    bm = bmesh.new()
    try:
        for z in (6, 3, 0):
            bmesh.ops.create_cube(bm, size=2, matrix=Matrix.Translation((0, 0, z)))
        index_mesh(bm)
        for f in bm.faces:
            f.select_set(False)
            if f.calc_center_median().z > 4:
                f.hide_set(True)
        bottom = min(bm.faces, key=lambda f: f.calc_center_median().z)
        top = next(f for f in bm.faces if f.calc_center_median().z == 1)
        bottom.select_set(True)
        picker = PlanePicker()
        picker.bm = bm
        picker.capture_planes(SimpleNamespace(area=None), [bottom], Vector())
        assert len(picker.plane_sources) == 6
        hit = picker.plane_tree.ray_cast((0, 0, 10), (0, 0, -1))[2]
        assert hit is not None
        assert picker.planes[picker.reference_plane(hit)][0] == top.index
        assert picker.reference_plane(None) == 0
    finally:
        bm.free()


check_plane_pick()


def cube():
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    ops.primitive_cube_add()
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_mode(type='VERT')
    ops.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    index_mesh(bm)
    bm.faces.active = None
    v = max(bm.verts, key=lambda v: sum(v.co))
    v.select_set(True)
    bm.select_history.add(v)
    return bm, v


for mode in ('PUSH','FREE','SLIDE'):
    for sign in (-1, 1):
        bm,v = cube()
        delta = Vector((.1, .02, -.06)) * sign
        if mode == 'SLIDE':
            delta = Vector((-1,0,0)) if sign < 0 else Vector((0,-1,0))
        expected = v.co + (v.normal*.12*sign if mode=='PUSH' else delta)
        assert ops.ngon_move_vertex_topology(grab_mode=mode, distance=.12*sign,
                                              offset=(0,0,0) if mode=='PUSH' else delta, factor=.5) == {'FINISHED'}
        index_mesh(bm)
        assert (v.co-expected).length < 1e-5 and v.select
        validate(bm, {})
        if mode == 'PUSH':
            assert len(bm.faces) == 9
    print('Vertex',mode,'passed')
bm,v = cube()
assert ops.ngon_move_vertex_topology(offset=(-2,0,0), weld=True) == {'FINISHED'}
index_mesh(bm)
validate(bm, {})
assert len(bm.verts) == 7 and sum(v.select for v in bm.verts) == 1

# The local Z axis is horizontal on screen after rotating the object.
from math import pi
from mathutils import Matrix
from types import SimpleNamespace as NS
from ngon_low_poly.operators.projection import DragView, cursor_offset
from ngon_low_poly.operators.edge_grab import EdgeGrab
from ngon_low_poly.operators.face_rotate import RotationDrag

def fields(draw, **properties):
    keys = []
    layout = NS(prop=lambda op, name, **kw: keys.append(name), label=lambda text: keys.append(text))
    draw(NS(layout=layout, **properties), None)
    return keys

assert fields(EdgeGrab.draw, grab_mode='SLIDE', vertex=False) == ['grab_mode', 'factor', 'extend']
assert fields(EdgeGrab.draw, grab_mode='SLIDE', vertex=True) == ['grab_mode', 'factor', 'offset']
assert fields(EdgeGrab.draw, grab_mode='FREE') == ['grab_mode', 'offset']
assert fields(EdgeGrab.draw, grab_mode='PUSH', vertex=False, single_edge=True,
              direction='X') == ['grab_mode', 'direction', 'distance', 'parallel']
assert fields(EdgeGrab.draw, grab_mode='PUSH', vertex=True, adaptive=True,
              offset=(.1,0,0)) == ['grab_mode', 'offset', 'weld']
assert fields(EdgeGrab.draw, grab_mode='PUSH', vertex=True, plane_ids='0 1', plane_face='F0') == [
    'grab_mode', 'plane_face', 'plane_u', 'plane_v']
assert 'pivot' not in fields(RotationDrag.draw, use_center=True)
assert 'pivot' in fields(RotationDrag.draw, use_center=False)
drag = NS(grab_mode='SLIDE', factor=-.25, adaptive=True)
assert '-25.0%' in EdgeGrab.patch_readout(drag)
for drag.vertex, order in ((False, ('SLIDE','PUSH','FREE')), (True, ('PUSH','SLIDE','FREE'))):
    drag.grab_mode = order[0]
    for expected in (*order[1:], order[0]):
        drag.grab_mode = EdgeGrab.next_mode(drag)
        assert drag.grab_mode == expected
drag.vertex, drag.grab_mode = False, 'SLIDE'
assert 'G: push/pull' in EdgeGrab.patch_readout(drag)
drag.factor = 1
assert 'Weld on confirm' in EdgeGrab.patch_readout(drag)
drag.grab_mode, drag.lock, drag.offset = 'FREE', 'Y', (0,-.75,0)
assert 'Local Y -0.75' in EdgeGrab.patch_readout(drag)
bm,v = cube()
obj = bpy.context.edit_object
obj.rotation_euler.y = pi/2
bpy.context.view_layer.update()
ctx = NS(edit_object=obj, area=NS(regions=[NS(type='WINDOW',width=800,height=600)]),
         region_data=NS(perspective_matrix=Matrix.Identity(4)))
delta = cursor_offset(ctx, v.co, Vector((40,30)), 'Z')
assert (delta-Vector((0,0,.1))).length < 1e-5
world = obj.matrix_world.to_3x3() @ delta
assert (world-Vector((.1,0,0))).length < 1e-5 and abs(v.normal.dot(delta)) < .09
assert ops.ngon_move_vertex_topology(offset=delta) == {'FINISHED'}
assert (v.co-Vector((1,1,1.1))).length < 1e-5
bm,v = cube()
e = next(e for e in v.link_edges if e.other_vert(v).co.x < 0)
e.select_set(True)
assert ops.ngon_move_edge_topology(direction='Z',distance=.1) == {'FINISHED'}
edge, = [e for e in bm.edges if e.select]
assert all(abs(v.co.z-1.1)<1e-5 and abs(v.co.y-1)<1e-5 for v in edge.verts)
print('Local axes and vertex weld passed')

# A rejected move stays adjustable. A second confirmation cannot turn
# the same invalid preview into an edit or duplicate a warning.
bm, v = cube()
headers = []
ctx.area.header_text_set = headers.append
ctx.edit_object = bpy.context.edit_object
grab = EdgeGrab()
grab.bm, grab.vertex, grab.adaptive = bm, True, False
grab.refresh = lambda context: bm.normal_update()
grab.refresh_patch = lambda context, replaced: grab.refresh(context)
grab.start_patch(ctx, NS(mouse_x=0, mouse_y=0), 'FREE')
grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=-2000, mouse_y=0, shift=False))
for key in ('LEFTMOUSE', 'RET'):
    assert grab.modal(ctx, NS(type=key, value='PRESS')) == {'RUNNING_MODAL'}
    assert 'Adjust movement' in headers[-1] and 'confirm' not in headers[-1]
grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=-20, mouse_y=0, shift=False))
assert 'confirm' in headers[-1] and not grab.patch_error
assert grab.modal(ctx, NS(type='RET', value='PRESS')) == {'FINISHED'}
assert headers[-1] is None and abs(v.co.x-.95) < 1e-5
print('Blocked grab adjustment passed')
for vertex in (True, False):
    bm, v = cube()
    if vertex:
        command = ops.ngon_move_vertex_topology
    else:
        next(iter(v.link_edges)).select_set(True)
        command = ops.ngon_move_edge_topology
    assert command(grab_mode='SLIDE', factor=1, offset=(-1,0,0)) == {'FINISHED'}
    index_mesh(bm)
    validate(bm, {})
    assert len(bm.verts) == (7 if vertex else 6)
    assert sum(v.select for v in bm.verts) == (1 if vertex else 2)
    assert all(e.is_manifold for e in bm.edges)
print("Slide endpoint welds passed")
# A rail receding from the viewer must land at the cursor in screen space.
rail = bmesh.new()
a = rail.verts.new((0, 0, 0))
b = rail.verts.new((1, 0, 2))
rail.edges.new((a,b))
ctx.edit_object = NS(matrix_world=Matrix.Identity(4))
ctx.region_data.perspective_matrix[3][2] = 1
view = DragView(ctx)
ray = view.project(b.co)[0] - view.project(a.co)[0]
for fraction in (.1, .5, .9):
    other, t = view.slide(a, ray*fraction, False)
    assert other == b
    assert (view.project(a.co.lerp(b.co, t))[0] - ray*fraction).length < 1e-4
    reverse, back = view.slide(b, -ray*(1-fraction), False)
    assert reverse == a and abs(t+back-1) < 1e-5
assert view.slide(a, ray*.95, True)[1] == 1
assert view.snap_neighbor(a, ray) == b
c = rail.verts.new((0,0,1))
rail.edges.new((a,c))
assert view.snap_neighbor(a, Vector((0,0))) is None
rail.free()
print("Perspective slide and edge-on snap passed")

# Local X recedes into depth. Project known offsets and recover them
# with a perpendicular component of mouse noise.
ctx.edit_object.matrix_world = Matrix.Rotation(-pi/4, 4, 'Y') @ Matrix.Diagonal((2., .5, 1., 1.))
view = DragView(ctx)
center = Vector((0, 0, 0))
for distance in (-.15, .25, .7):
    expected = Vector((distance, 0, 0))
    drag = view.project(expected)[0] + Vector((0, 30))
    assert (cursor_offset(ctx, center, drag, 'X') - expected).length < 1e-5
past = cursor_offset(ctx, center, Vector((450, 0)), 'X')
assert 0 < past.x < 4
ctx.edit_object.matrix_world = Matrix.Rotation(.001, 4, 'Y')
assert abs(cursor_offset(ctx, center, Vector((40, 0)), 'Z').z - .1) < 1e-5
print("Perspective locks and end-on stability passed")
# Two disjoint selections land on one continuous row. The middle edge
# must remain unselected and the active edge must follow the slide.
from ngon_low_poly.geometry.grab import bounded_free_offset, commit_grab
grid = bmesh.new()
rows = [[grid.verts.new((x,y,0)) for x in range(4)] for y in range(3)]
for a, b in zip(rows, rows[1:]):
    for x in range(3):
        grid.faces.new([a[x], a[x+1], b[x+1], b[x]])
index_mesh(grid)
for x in (2, 0):
    edge = grid.edges.get(rows[0][x:x+2])
    edge.select_set(True)
    grid.select_history.add(edge)
assert commit_grab(grid, 'SLIDE', (0,0,0), 1, True, vertex=False, weld=False)
assert sum(e.select for e in grid.edges) == 2
assert not grid.edges.get(rows[1][1:3]).select
assert grid.select_history.active == grid.edges.get(rows[1][:2])
validate(grid, {})
grid.free()
print("Disjoint slide selection passed")
# A subpixel bevel should give the same limit regardless of overshoot.
detail = bmesh.new()
bmesh.ops.create_cube(detail, size=2)
bmesh.ops.bevel(detail, geom=list(detail.edges) + list(detail.verts),
                offset=.0001, segments=1, affect='EDGES')
index_mesh(detail)
v = max(detail.verts, key=lambda v: (v.co.z, v.co.x + v.co.y))
v.select_set(True)
start = v.co.copy()
for distance in (.01, .1, 1., 10.):
    limited = bounded_free_offset(detail, (distance, 0, 0), vertex=True)
    assert abs(limited.x - .0002) < 1e-6, limited
    assert v.co == start and v.select
detail.free()
print("Subpixel bevel limits passed")
# Only count the moved corner's incident panels in a retained-move warning.
bm, _ = cube()
ops.select_all(action='SELECT')
ops.subdivide(number_cuts=1)
ops.select_all(action='DESELECT')
max(bm.verts, key=lambda v: sum(v.co)).select_set(True)
min(bm.verts, key=lambda v: sum(v.co)).co.z += .02
index_mesh(bm)
notices = []
grab.report = lambda severity, message: notices.append((severity, message))
grab.offset = Vector((.1, .05, .12))
grab.apply_edit(bm)
assert notices == [({'WARNING'}, 'Free move kept. 3 connected faces are non-planar')], notices
print('Local residual warp warning passed')
# A signed edge slide remains exact until cleared or canceled.
bm, v = cube()
edge = next(iter(v.link_edges))
edge.select_set(True)
ctx.edit_object = bpy.context.edit_object
grab.bm, grab.vertex, grab.adaptive = bm, False, False
grab.start_patch(ctx, NS(mouse_x=0, mouse_y=0), 'SLIDE')
for key in ('MINUS', 'PERIOD', 'FIVE'):
    grab.modal(ctx, NS(type=key, value='PRESS'))
assert grab.factor == -.5
for point, start in grab.coords.items():
    assert abs((point.co - start).length - 1) < 1e-6
for key in ('BACK_SPACE', 'BACK_SPACE', 'ONE'):
    grab.modal(ctx, NS(type=key, value='PRESS'))
assert grab.patch_error and grab.modal(ctx, NS(type='RET', value='PRESS')) == {'RUNNING_MODAL'}
assert grab.modal(ctx, NS(type='ESC')) == {'CANCELLED'}
assert all(point.co == start for point, start in grab.coords.items())
print('Typed edge factor and endpoint guard passed')

# Choose a side, hold Alt and cross the origin. Releasing Alt restores
# the other side. A full extension must never weld either endpoint.
from ngon_low_poly.geometry.grab import rails
for sign in (-1, 1):
    bm, corner = cube()
    edge = next(iter(corner.link_edges))
    edge.select_set(True)
    ctx.edit_object = bpy.context.edit_object
    grab.bm, grab.adaptive = bm, True
    grab.start_patch(ctx, NS(mouse_x=0, mouse_y=0), 'SLIDE')
    expected = {v: 2*v.co - w.co for v,w in rails({edge}, sign>0).items()}
    grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=sign*20, mouse_y=0, shift=False))
    grab.modal(ctx, NS(type='LEFT_ALT', value='PRESS'))
    grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=-sign*200, mouse_y=0, shift=False))
    assert grab.extend and grab.factor == sign
    assert all(v.co == p for v,p in expected.items())
    if sign < 0:
        grab.modal(ctx, NS(type='LEFT_ALT', value='RELEASE'))
        assert not grab.extend and abs(grab.factor) < 1
        assert grab.modal(ctx, NS(type='ESC')) == {'CANCELLED'}
        assert all(v.co == p for v,p in grab.coords.items())
    else:
        assert grab.modal(ctx, NS(type='RET', value='PRESS')) == {'FINISHED'}
        assert len(bm.verts) == 8 and all(v.co == p for v,p in expected.items())
        validate(bm, {})
print('Edge rail extension passed')
# Compare the local coordinate-only preview to Blender's full normal pass.
for vertex in (True, False):
    bm, _ = cube()
    ops.select_all(action='SELECT')
    ops.subdivide(number_cuts=10)
    ops.select_all(action='DESELECT')
    corner = max(bm.verts, key=lambda v: sum(v.co))
    item = corner if vertex else next(iter(corner.link_edges))
    item.select_set(True)
    ctx.edit_object = bpy.context.edit_object
    ctx.area.tag_redraw = lambda: None
    tool = EdgeGrab()
    tool.bm, tool.mesh = bm, ctx.edit_object.data
    tool.adaptive, tool.vertex = True, vertex
    tool.start_patch(ctx, NS(mouse_x=0, mouse_y=0), 'FREE')
    assert len(tool.patch_vertices) * 8 <= len(bm.verts)
    for dx in (8, -4, 0):
        tool.delta.x = dx
        tool.patch_preview(ctx)
        normals = {element: element.normal.copy() for element in (*bm.verts, *bm.faces)}
        bm.normal_update()
        assert max((element.normal - n).length for element, n in normals.items()) < 1e-5
    assert all(v.co == start for v, start in tool.coords.items())
print('Local edge and vertex preview normals passed')

# Exercise the fixed plane drag on a small island of a large edit mesh.
from ngon_low_poly.operators.face_rotate import FaceRotationDrag
bmesh.ops.create_cube(bm, size=4)
index_mesh(bm)
panel = max(bm.faces, key=lambda f: f.calc_center_median().z)
rotation = FaceRotationDrag()
rotation.bm, rotation.mesh, rotation.face = bm, tool.mesh, panel
rotation.use_center, rotation.axis, rotation.axis_name = True, (1,0,0), 'X'
rotation.capture_geometry()
for angle in (.2, -.3, 0):
    rotation.angle = angle
    rotation.preview(ctx)
    normals = {element: element.normal.copy() for element in (*bm.verts, *bm.faces)}
    bm.normal_update()
    assert max((element.normal - n).length for element, n in normals.items()) < 1e-5
rotation.cancel(ctx)
assert all(v.co == start for v, start in rotation.original.items())
print('Local plane preview normals passed')
# Alt holds the rail across the origin. A factor of -1 extends, never welds.
bm, v = cube()
ctx.edit_object = bpy.context.edit_object
ctx.region_data.perspective_matrix = Matrix.Identity(4)
grab.vertex, grab.adaptive, grab.bm = True, True, bm
grab.start_patch(ctx, NS(mouse_x=0, mouse_y=0), 'SLIDE')
grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=-50, mouse_y=0, shift=False))
grab.modal(ctx, NS(type='LEFT_ALT', value='PRESS'))
grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=100, mouse_y=0, shift=False))
assert abs(v.co.x-1.25) < 1e-6 and grab.factor < 0
assert grab.modal(ctx, NS(type='RET', value='PRESS')) == {'FINISHED'}
assert abs(v.co.x-1.25) < 1e-6 and len(bm.verts) == 8
bm, v = cube()
assert ops.ngon_move_vertex_topology(grab_mode='SLIDE', factor=-1, offset=(-1,0,0)) == {'FINISHED'}
assert v.co.x == 3 and len(bm.verts) == 8
bm, v = cube()
ctx.edit_object = bpy.context.edit_object
grab.bm = bm
bm.faces.active = max(v.link_faces, key=lambda f:f.normal.z)
ctx.region = NS(type='WINDOW', width=800, height=600, x=40, y=30)
ctx.region_data.view_matrix = Matrix.Rotation(.5, 4, 'X')
ctx.region_data.is_perspective = False
ctx.region_data.view_perspective = 'ORTHO'
ctx.region_data.perspective_matrix = Matrix.Diagonal((.25,.25,-.1,1.)) @ ctx.region_data.view_matrix
grab.start_patch(ctx, NS(mouse_x=440, mouse_y=294), 'PUSH')
grab.modal(ctx, NS(type='LEFT_ALT', value='PRESS', mouse_x=440, mouse_y=294))
grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=460, mouse_y=314, shift=False))
assert v.co.x > 1 and v.co.y > 1 and abs(v.co.z-1) < 1e-6
# Crossing onto the +Y side only changes the plane on a fresh Alt press.
grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=460, mouse_y=396, shift=False))
assert abs(v.co.z-1) < 1e-6
grab.modal(ctx, NS(type='LEFT_ALT', value='RELEASE'))
grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=450, mouse_y=395, shift=False))
grab.modal(ctx, NS(type='LEFT_ALT', value='PRESS', mouse_x=450, mouse_y=395))
assert grab.plane_face == next(f'F{f.index}' for f in v.link_faces if f.normal.y > .99)
assert abs(v.co.y-1) < 1e-6 and v.co.z < .9, v.co
grab.modal(ctx, NS(type='WHEELUPMOUSE', value='PRESS'))
assert grab.planes[grab.plane_index][1].y > .99
grab.modal(ctx, NS(type='LEFT_ALT', value='RELEASE'))
assert grab.plane_face == 'NONE'
grab.modal(ctx, NS(type='MOUSEMOVE', mouse_x=460, mouse_y=314, shift=False))
grab.modal(ctx, NS(type='LEFT_ALT', value='PRESS', mouse_x=460, mouse_y=314))
assert abs(v.co.z-1) < 1e-6
expected = v.co.copy()
picked = bm.faces.active.index
assert grab.modal(ctx, NS(type='LEFTMOUSE', value='PRESS')) == {'FINISHED'}
assert grab.plane_face == f'F{picked}'
assert v.co == expected
validate(bm, {})
print('Alt extension and incident plane passed')

# Replay registered properties on an oblique panel. Offsets are distances
# along two unit tangents even when neither is a local coordinate axis.
from ngon_low_poly.operators.edge_grab import plane_axes
for vertex in (True, False):
    bm, v = cube()
    top = max(v.link_faces, key=lambda f: f.normal.z)
    if not vertex:
        next(e for e in v.link_edges if e in top.edges and e.other_vert(v).co.y < 0).select_set(True)
    bmesh.ops.rotate(bm, verts=list(bm.verts), cent=Vector(),
                     matrix=Matrix.Rotation(.4, 3, 'Y') @ Matrix.Rotation(.2, 3, 'X'))
    index_mesh(bm)
    normal = top.normal.copy()
    u, w = plane_axes(normal)
    starts = [p.co.copy() for p in bm.verts if p.select]
    command = ops.ngon_move_vertex_topology if vertex else ops.ngon_move_edge_topology
    assert command(plane_ids=str(top.index), plane_face=f'F{top.index}',
                   plane_u=.08, plane_v=.03) == {'FINISHED'}
    for start in starts:
        delta = min((p.co-start for p in bm.verts if p.select), key=lambda d:d.length)
        assert abs(delta.dot(normal)) < 1e-5 and abs(delta.dot(u)-.08) < 1e-5
        assert abs(delta.dot(w)-.03) < 1e-5
    validate(bm, {})
print("Oblique face-plane offsets passed")
# An outgoing edge can follow the plane at one end. After an adjacent
# split even the fragment that no longer touches it remains usable in F9.
for split in (False, True):
    bm, v = cube()
    top = max(v.link_faces, key=lambda f: f.normal.z)
    edge = next(e for e in v.link_edges if e not in top.edges)
    edge.select_set(True)
    if split:
        bmesh.utils.face_split(top, *(p for p in top.verts if p.co.x != p.co.y))
        index_mesh(bm)
        top = next(f for f in bm.faces if f.normal.z > .99 and v not in f.verts)
    starts = [p.co.copy() for p in edge.verts]
    assert ops.ngon_move_edge_topology(plane_ids=str(top.index), plane_face=f'F{top.index}',
                                       plane_u=.08, plane_v=.03) == {'FINISHED'}
    for start in starts:
        end = start + Vector((.08, .03, 0))
        assert min((p.co-end).length for p in bm.verts if p.select) < 1e-5
    validate(bm, {})
print("Edge offsets on whole and split reference faces passed")
# A local fit can retain an open panel without moving a separate island.
bpy.ops.object.mode_set(mode='OBJECT')
ops.primitive_plane_add()
bpy.ops.object.mode_set(mode='EDIT')
ops.select_mode(type='VERT')
ops.select_all(action='DESELECT')
bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
corner = next(iter(bm.verts))
corner.select_set(True)
neighbors = {v:v.co.copy() for v in bm.verts if v != corner}
remote = bmesh.ops.create_cube(bm, size=.001, matrix=Matrix.Translation((5,0,0)))
fixed = {v:v.co.copy() for v in remote['verts']}
bpy.context.window_manager.ngon_min_width = .01
assert ops.ngon_move_vertex_topology(offset=(0,0,.1)) == {'FINISHED'}
assert len(bm.faces) == 7 and abs(corner.co.z-.1) < 1e-6
assert all(0 < (v.co-p).length <= .05 for v,p in neighbors.items())
assert all(v.co == p for v,p in fixed.items())
bpy.context.window_manager.ngon_min_width = 0
validate(bm, {})
print("Bounded local fit and untouched small details passed")
addon.unregister()
