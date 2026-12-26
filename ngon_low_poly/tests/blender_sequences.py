"""Repeat registered operations on evolving meshes in background Blender."""
from pathlib import Path
from random import Random
import sys

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate

addon.register()
ops = bpy.ops.mesh


def state(bm):
    return ([(tuple(v.co), v.select) for v in bm.verts],
            [(tuple(v.index for v in f.verts), f.select) for f in bm.faces],
            bm.faces.active.index)


for seed in range(5):
    rng = Random(seed)
    if seed % 2:
        ops.primitive_cone_add(vertices=5, radius2=0)
    else:
        ops.primitive_cube_add()
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_mode(type='FACE')
    data = bpy.context.edit_object.data
    bm = bmesh.from_edit_mesh(data)
    index_mesh(bm)
    accepted = 0
    splits = 0
    for step in range(40):
        ops.select_all(action='DESELECT')
        face = rng.choice(list(bm.faces))
        face.select_set(True)
        bm.faces.active = face
        before = state(bm)
        if step == 0 and not seed % 2:
            assert ops.ngon_translate_topology(distance=-100) == {'CANCELLED'}
            index_mesh(bm)
            assert state(bm) == before
        if step % 2:
            result = ops.ngon_translate_topology(distance=rng.uniform(-.06, .06))
        else:
            axis = tuple(rng.uniform(-1, 1) for _ in range(3))
            result = ops.ngon_rotate_topology(axis=axis, angle=rng.uniform(-.09, .09))
        bm = bmesh.from_edit_mesh(data)
        index_mesh(bm)
        validate(bm, {})
        assert all(e.is_manifold for e in bm.edges), (seed, step)
        assert len(bm.verts)-len(bm.edges)+len(bm.faces) == 2
        if result == {'FINISHED'}:
            accepted += 1
            splits += len(bm.verts) > len(before[0])
            assert [f for f in bm.faces if f.select] == [bm.faces.active]
        else:
            assert result == {'CANCELLED'} and state(bm) == before, (seed, step)
    print('Sequence', seed, accepted, 'accepted,', splits, 'splits')
    assert accepted >= 30
    if seed % 2:
        assert splits
    bpy.ops.object.mode_set(mode='OBJECT')
addon.unregister()
