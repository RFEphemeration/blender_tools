"""Compare an inset lid tilt and lift through Blender's registered operators."""
from pathlib import Path
import sys
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.constraints import warped

addon.register()
ops = bpy.ops.mesh


def count():
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    bm.normal_update()
    assert all(e.is_manifold for e in bm.edges)
    return sum(warped(f) for f in bm.faces)


for planar in (False, True):
    ops.primitive_cube_add()
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_mode(type='FACE')
    ops.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    face = max(bm.faces, key=lambda f: f.normal.z)
    face.select_set(True)
    bm.faces.active = face
    ops.inset(thickness=.25, depth=.25)
    assert count() == 0
    if planar:
        assert ops.ngon_rotate_topology(angle=.12) == {'FINISHED'}
        assert count() == 0
        assert ops.ngon_translate_topology(distance=.08) == {'FINISHED'}
        assert count() == 0
        print("Planar tilt and lift passed without repairs")
    else:
        bpy.ops.transform.rotate(value=.12, orient_axis='X', orient_type='LOCAL')
        print('Native tilt warped', count())
        lid, = [f for f in bm.faces if f.select]
        bpy.ops.transform.translate(value=lid.normal * .08)
        print('Native lift warped', count())
        if count():
            ops.select_all(action='SELECT')
            ops.face_make_planar(repeat=20)
            print('After one repair', count())
    bpy.ops.object.mode_set(mode='OBJECT')
