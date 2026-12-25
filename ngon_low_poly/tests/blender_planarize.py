"""Regression for the all-selected incompatible planes.blend fixture.

Run in background with --disable-autoexec. Pass -- --project for direct mode.
"""
from pathlib import Path
import sys
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.constraints import warped
from ngon_low_poly.geometry.topology import index_mesh, validate

addon.register()
bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
index_mesh(bm)
assert len(bm.faces) == 26 and all(f.select for f in bm.faces)
assert sum(warped(f) for f in bm.faces) == 9
before = [v.co.copy() for v in bm.verts]
normals = {f: f.normal.copy() for f in bm.faces}
loops = [tuple(v.index for v in f.verts) for f in bm.faces]
preserve = '--project' not in sys.argv
assert bpy.ops.mesh.ngon_make_planar(preserve=preserve) == {'FINISHED'}
index_mesh(bm)
validate(bm, normals)
assert all(f.select and not warped(f) for f in bm.faces)
assert [tuple(v.index for v in f.verts) for f in bm.faces] == loops
assert len(before) == len(bm.verts) and all(e.is_manifold for e in bm.edges)
travel = max((v.co - p).length for v, p in zip(bm.verts, before))
assert 0 < travel < .12
error = max(abs((v.co-f.verts[0].co).dot(f.normal)) for f in bm.faces for v in f.verts)
print("Planarization passed", preserve, "maximum displacement", travel, "plane error", error)
addon.unregister()
