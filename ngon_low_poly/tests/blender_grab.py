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
from ngon_low_poly.operators.edge_grab import cursor_offset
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
addon.unregister()
