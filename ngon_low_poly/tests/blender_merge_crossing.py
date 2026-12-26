import sys, bpy, bmesh
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
addon.register()
from ngon_low_poly.geometry.topology import *
from ngon_low_poly.operators.face_rotate_topology import RotationSession
bm=bmesh.from_edit_mesh(bpy.context.edit_object.data)
index_mesh(bm)
f=bm.faces.active
sel=[x.index for x in bm.faces if x.select]
assert sel == [1, 4]
mode = 'ACTIVE' if '--active' in sys.argv else 'AVERAGE'
normal = f.normal.copy() if mode == 'ACTIVE' else (f.normal + bm.faces[1].normal).normalized()
rim = {v for i in sel for v in bm.faces[i].verts}
fixed = {v: v.co.copy() for v in bm.verts if v not in rim}
assert bpy.ops.mesh.ngon_merge(mode=mode) == {'FINISHED'}
assert bm.faces.active.normal.dot(normal) > .99999
assert set(bm.faces.active.verts) == rim
assert all(v.co == point for v, point in fixed.items())
index_mesh(bm)
validate(bm, {})
print(mode, "crossing merge passed")
