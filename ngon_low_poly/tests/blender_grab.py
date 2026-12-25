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
                                              offset=delta, factor=.5) == {'FINISHED'}
        index_mesh(bm)
        assert (v.co-expected).length < 1e-5 and v.select
        validate(bm, {})
        if mode == 'PUSH':
            assert len(bm.faces) == 9
    print('Vertex',mode,'passed')
addon.unregister()
