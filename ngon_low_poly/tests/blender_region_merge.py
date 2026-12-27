"""Exercise the complex Edit Mode fixtures on disposable BMesh copies."""
from pathlib import Path
from types import SimpleNamespace
import sys
import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ngon_low_poly.geometry.constraints import warped
from ngon_low_poly.geometry.topology import index_mesh
from ngon_low_poly.operators.face_merge import FaceMerge


def check(source, indices):
    for active in (None, *indices):
        bm = source.copy()
        try:
            index_mesh(bm)
            for f in bm.faces:
                f.select_set(f.index in indices)
            faces = [bm.faces[i] for i in indices]
            bm.faces.active = None if active is None else bm.faces[active]
            expected = (sum((f.normal * f.calc_area() for f in faces), Vector()).normalized()
                        if active is None else bm.faces.active.normal.copy())
            old_flat = [f for f in bm.faces if not f.select and not warped(f)]
            rim = {v for f in faces for v in f.verts}
            neighbors = [f for f in bm.faces if not f.select and warped(f)
                         and not rim.isdisjoint(f.verts)]
            max_splits = sum(len(f.verts)-3 for f in neighbors)
            settings = SimpleNamespace(mode='AVERAGE' if active is None else 'ACTIVE', strict=False)
            FaceMerge.apply_edit(settings, bm)
            result = bm.faces.active
            assert result.select and not warped(result)
            assert (expected-result.normal).length < 1e-5
            split_count = len(bm.faces) - (len(source.faces)-len(indices)+1)
            assert 0 <= split_count <= max_splits
            assert [f for f in bm.faces if f.select] == [result]
            assert all(f.is_valid and not warped(f) for f in old_flat)
            assert all(e.is_manifold for e in bm.edges)
        finally:
            bm.free()
    print('Region merge passed', indices)


source = bmesh.from_edit_mesh(bpy.context.edit_object.data).copy()
index_mesh(source)
if Path(bpy.data.filepath).stem == 'blocked edge move':
    pairs = [tuple(f.index for f in e.link_faces) for e in source.edges
             if e.is_manifold and all(len(f.verts) == 3 for f in e.link_faces)]
    assert len(pairs) == 4
    for pair in pairs:
        check(source, pair)
elif Path(bpy.data.filepath).stem == 'complex_edge':
    check(source, (1, 8, 12))
else:
    pair = tuple(f.index for f in source.faces if f.select)
    assert len(pair) == 2
    check(source, pair)
source.free()
