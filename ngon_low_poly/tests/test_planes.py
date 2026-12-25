import math
import unittest
from ngon_low_poly.geometry.planes import Plane, dot
from ngon_low_poly.geometry.intersections import closest_intersection
from ngon_low_poly.simplification.objective import Goals


class GeometryTests(unittest.TestCase):
    def test_three_planes(self):
        planes = [Plane(n, i) for i, n in enumerate([(1,0,0), (0,1,0), (0,0,1)])]
        self.assertEqual(closest_intersection((4,5,6), planes), (0,1,2))

    def test_redundant(self):
        p = Plane((1,0,0), 3)
        self.assertEqual(closest_intersection((0,4,5), [p, p]), (3,4,5))
        with self.assertRaises(ValueError):
            closest_intersection((0,4,5), [p, p.translated(1)])

    def test_pivot(self):
        p = Plane((0,0,1), 3).rotated((1,0,0), (0,2,3), math.pi/2)
        self.assertAlmostEqual(p.normal[1], -1)
        self.assertAlmostEqual(dot(p.normal, (0,2,3)), p.offset)

    def test_joint_cost(self):
        goals = Goals(10, 4, 0.01, 1, 1)
        self.assertGreater(goals.cost(11, 6), goals.cost(12, 5))
        self.assertEqual(goals.cost(9, 3), 0)
