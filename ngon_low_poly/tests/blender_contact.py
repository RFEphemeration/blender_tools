"""Sweep through the contact where a rotating cube loses a side."""
import sys
from pathlib import Path
from math import atan
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ngon_low_poly.geometry.solid import ConvexSolid
from ngon_low_poly.geometry.planes import Plane

solid = ConvexSolid([Plane(n, 1) for n in [(1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,-1)]])
top = Plane((0,0,1), 1)
for i in range(-30, 31):
    target = top.rotated((1,0,0), (0,0,1), atan(2) + i*1e-7)
    points, faces = solid.cut(target)
    if abs(i) > 10:
        assert len(points) == (8 if i < 0 else 6)
    assert all(abs(sum(a*b for a,b in zip(target.normal, points[j]))-target.offset) < 1e-5
               for j in faces[0])
print("Contact sweep passed")
