"""Run with background Blender. Times exclude startup and mesh creation."""
import sys
from pathlib import Path
from time import perf_counter
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.simplification.objective import Goals
from ngon_low_poly.simplification.optimizer import plan

for size in (2, 3):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=size, radius=1)
    index_mesh(bm)
    n = len(bm.faces)
    goals = Goals(len(bm.verts)//2, n//2, .00175, 1, 1, n//2)
    start = perf_counter()
    result = plan(bm, goals)
    elapsed = perf_counter()-start
    validate(bm, {})
    print(n, 'faces', round(elapsed, 4), 'seconds', result, len(bm.faces), flush=True)
    bm.free()
