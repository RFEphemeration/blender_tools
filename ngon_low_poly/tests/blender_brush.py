"""Headless brush geometry, repeatability, and boundary regression tests."""
import sys
from pathlib import Path
import bpy
import bmesh
from mathutils import Vector, Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.geometry.brush import sculpt
from ngon_low_poly.operators.brush import footprint

addon.register()
settings = bpy.context.window_manager.ngon_brush
base = bmesh.new()
bmesh.ops.create_grid(base, x_segments=14, y_segments=14, size=2)
index_mesh(base)
center = min(base.faces,key=lambda f:f.calc_center_median().length)
weights = footprint(center, Vector((0,0,0)),1.4,Matrix.Identity(4),Vector((0,0,-1)))
assert 10 < len(weights) < len(base.faces)
outside = {tuple(v.co) for v in base.verts if any(f.index not in weights for f in v.link_faces)}


def run(seed, facets):
    settings.seed = seed
    bm = base.copy()
    try:
        start,end = sculpt(bm,weights,settings,facets)
        print('patch',seed,facets,start,end)
        validate(bm,{})
        coords = sorted(tuple(v.co) for v in bm.verts)
        assert outside.issubset(coords)
        if facets:
            assert max(abs(p[2]) for p in coords) > .001
        else:
            assert end[0] < start[0] and end[1] < start[1]
        return coords
    finally:
        bm.free()


run(1, False)
assert run(1,True) != run(2,True)
assert run(1,True) == run(1,True)
base.free()

for seed in (1,2,3):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm,size=2)
    index_mesh(bm)
    settings.seed=seed
    start,end = sculpt(bm,{0:1},settings,True)
    print('Cube patch', seed,start,end, [tuple(v.co) for v in bm.verts if v.co.length < 1.7])
    validate(bm,{})
    assert len(bm.verts) == 9
    bm.free()

base = bmesh.new()
bmesh.ops.create_icosphere(base,subdivisions=4,radius=1)
index_mesh(base)
weights = {f.index:1 for f in base.faces if f.calc_center_median().z>.4}
for seed in range(11):
    settings.seed = seed
    bm = base.copy()
    start,end = sculpt(bm, weights, settings,seed > 0)
    validate(bm,{})
    assert end[0] < start[0] and end[1] < start[1] and end[2] < start[2]
    assert all(e.is_manifold for e in bm.edges)
    bm.free()
base.free()
addon.unregister()
print('Brush tests passed')
