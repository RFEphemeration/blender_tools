"""Run in background Blender with factory settings."""
import sys
from pathlib import Path
import bpy
import bmesh

source = sys.argv[-1] if '--' in sys.argv else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(source))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh
from ngon_low_poly.simplification.normal_clustering import clusters

ops = bpy.ops.mesh
addon.register()


def mesh():
    bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
    index_mesh(bm)
    return bm


def setup(points=None, faces=None):
    if bpy.context.mode == 'EDIT_MESH':
        bpy.ops.object.mode_set(mode='OBJECT')
    if points is None:
        ops.primitive_cube_add()
    else:
        data = bpy.data.meshes.new("Test")
        data.from_pydata(points, [], faces)
        obj = bpy.data.objects.new("Test", data)
        bpy.context.collection.objects.link(obj)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    ops.select_mode(type='FACE')
    ops.select_all(action='DESELECT')
    bm = mesh()
    face = max(bm.faces, key=lambda f: f.normal.z)
    face.select_set(True)
    bm.faces.active = face
    return bm


def corner(bm, vertex):
    ops.select_mode(type='VERT')
    ops.select_all(action='DESELECT')
    vertex.select_set(True)


bm = setup()
assert ops.ngon_translate(distance=0.5) == {'FINISHED'}
assert all(abs(v.co.z-1.5) < 1e-5 for v in mesh().faces.active.verts)
before = [v.co.copy() for v in mesh().verts]
assert ops.ngon_translate(distance=-2.5) == {'CANCELLED'}
assert before == [v.co for v in mesh().verts]
assert ops.ngon_rotate(angle=0.2) == {'FINISHED'}
assert sum(abs(f.normal.z) < 1e-5 for f in mesh().faces) == 4

for mode in ['AVERAGE', 'ACTIVE']:
    bm = setup([(-1,0,0), (0,-1,0), (1,0,0), (0,1,1)], [(0,1,2), (0,2,3)])
    for f in bm.faces:
        f.select_set(True)
    expected = bm.faces.active.normal.copy() if mode == 'ACTIVE' else (
        bm.faces[0].normal + bm.faces[1].normal).normalized()
    assert ops.ngon_merge(mode=mode) == {'FINISHED'}
    assert len(mesh().faces) == 1 and mesh().faces[0].normal.dot(expected) > .99999

bm = setup()
corner(bm, bm.faces.active.verts[0])
assert ops.move_keep_normals(distance=.25) == {'FINISHED'}
assert len(mesh().faces) == 7

bm = setup([(1,0,0), (0,1,0), (-1,0,0), (0,-1,0), (0,0,1)],
           [(0,1,4), (1,2,4), (2,3,4), (3,0,4), (3,2,1,0)])
corner(bm, bm.verts[4])
assert ops.vertex_rip_merge_keep_normals(distance=.1) == {'FINISHED'}
assert len(mesh().verts) == 6
bm = mesh()
ops.select_all(action='DESELECT')
a, b = sorted(bm.verts, key=lambda v: -v.co.z)[:2]
for v in sorted([a,b], key=lambda v: -v.co.xy.length):
    v.select_set(True)
    bm.select_history.add(v)
assert ops.vertex_rip_merge_keep_normals(mode='MERGE') == {'FINISHED'}
assert len(mesh().verts) == 5

bm = setup()
assert ops.ngon_simplify(vertices=6, directions=5, preservation=0) == {'FINISHED'}
assert len(mesh().verts) == 6 and len(clusters(mesh().faces, .001)) == 5
assert all(e.is_manifold for e in mesh().edges)

bm = setup([(0,0,0),(1,0,0),(0,1,0),(2,0,0),(3,0,0),(2,1,.2)],
           [(0,1,2),(3,4,5)])
assert ops.ngon_simplify(vertices=6, directions=1) == {'FINISHED'}
assert len(clusters(mesh().faces, .001)) == 1
bm = setup([(0,0,0),(1,0,0),(0,1,0),(2,0,0),(3,0,0),(2,1,0)],
           [(0,1,2),(3,5,4)])
assert len(clusters(bm.faces, .001)) == 2
addon.unregister()
print("Blender smoke tests passed")
