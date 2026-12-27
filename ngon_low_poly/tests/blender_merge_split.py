"""Open face merge split broken adjacent.blend with -- --active for Active Face."""
import sys
from pathlib import Path
import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.geometry.constraints import warped

addon.register()
bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
index_mesh(bm)
selection = [f for f in bm.faces if f.select]
assert len(selection) == 6
neighbor, = [f for f in bm.faces if warped(f)]
original = {}
for tri in bm.calc_loop_triangles():
    if tri[0].face == neighbor:
        a,b,c = (loop.vert.co for loop in tri)
        original[frozenset(loop.vert for loop in tri)] = (b-a).cross(c-a).normalized()
mode = 'ACTIVE' if '--active' in sys.argv else 'AVERAGE'
expected = (bm.faces.active.normal.copy() if mode == 'ACTIVE'
            else sum((f.normal * f.calc_area() for f in selection), Vector()).normalized())
assert bpy.ops.mesh.ngon_merge(mode=mode) == {'FINISHED'}
index_mesh(bm)
validate(bm, {})
assert all(e.is_manifold for e in bm.edges)
assert [f for f in bm.faces if f.select] == [bm.faces.active]
assert len(bm.faces.active.verts) == 10
assert (bm.faces.active.normal-expected).length < 1e-5
parts = {frozenset(f.verts): f for f in bm.faces}
for vertices, normal in original.items():
    assert parts[vertices].normal.dot(normal) > 0
print(mode, 'merge and neighbor split passed')
addon.unregister()
