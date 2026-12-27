"""Run on mereg_face_failure.blend in background Blender, without saving."""
from pathlib import Path
import sys
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate

addon.register()
mesh = bpy.context.edit_object.data
bm = bmesh.from_edit_mesh(mesh)
index_mesh(bm)
a, b = [f for f in bm.faces if f.select]
active = bm.faces.active
expected = active.normal.copy() if '--active' in sys.argv else (a.normal * a.calc_area() + b.normal * b.calc_area()).normalized()
mode = 'ACTIVE' if '--active' in sys.argv else 'AVERAGE'
original = [v.co.copy() for v in bm.verts]
assert bpy.ops.mesh.ngon_merge(mode=mode, strict=True) == {'CANCELLED'}
assert original == [v.co for v in bm.verts]
assert bpy.ops.mesh.ngon_merge(mode=mode) == {'FINISHED'}
index_mesh(bm)
validate(bm, {})
assert len(bm.faces) == 139 and len(bm.verts) == 72
assert len(bm.faces.active.verts) == 4 and bm.faces.active.select
assert (bm.faces.active.normal - expected).length < 1e-5
assert all(e.is_manifold for e in bm.edges)
print("Merge passed", mode)
addon.unregister()
