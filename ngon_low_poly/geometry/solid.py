"""Intersect a rotating half-space with a fixed convex solid."""
from itertools import combinations
from math import atan2, inf, isfinite
from .limits import CONTACT
from .planes import add, cross, dot, scale, unit


def interval(point, direction, planes, eps):
    """Clip an infinite line to the inside of each supporting plane."""
    low, high = -inf, inf
    for normal, offset in planes:
        slope = dot(direction, normal)
        gap = offset - dot(point, normal)
        if abs(slope) < 1e-10:
            if gap < -eps:
                return None
        elif slope > 0:
            high = min(high, gap / slope)
        else:
            low = max(low, gap / slope)
        if high < low - eps:
            return None
    return low, high


def boundary_lines(planes, eps, pairs=None):
    # Without the active plane some edges become rays. Cache them once
    # so each drag only has to cut the original solid by one plane.
    for a, b in combinations(planes, 2) if pairs is None else pairs:
        axis = cross(a.normal, b.normal)
        length2 = dot(axis, axis)
        if length2 < 1e-16:
            continue
        p = scale(cross(add(scale(b.normal, a.offset), scale(a.normal, -b.offset)),
                        axis), 1 / length2)
        direction = unit(axis)
        bounds = interval(p, direction, planes, eps)
        if bounds and bounds[1] - bounds[0] > eps:
            yield p, direction, bounds


def polygon(points, ids, normal):
    center = tuple(sum(points[i][j] for i in ids)/len(ids) for j in range(3))
    u = unit(add(points[ids[0]], scale(center, -1)))
    v = cross(normal, u)

    def angle(i):
        delta = add(points[i], scale(center, -1))
        return atan2(dot(delta, v), dot(delta, u))

    return sorted(ids, key=angle)


class ConvexSolid:
    def __init__(self, fixed, tolerance=CONTACT, pairs=None):
        self.fixed = fixed
        self.eps = tolerance
        self.lines = list(boundary_lines(fixed, tolerance, pairs))

    def cut(self, target):
        try:
            return self._cut(target)
        except ValueError:
            # Near contact, plane membership and point welding can disagree
            # on a sliver. Retry at the exact fixed corner within tolerance.
            gap = min((dot(target.normal, add(p, scale(axis, t))) - target.offset
                       for p, axis, bounds in self.lines for t in bounds if isfinite(t)),
                      key=abs, default=inf)
            if not 0 < abs(gap) <= self.eps:
                raise
            return self._cut(target.translated(gap))

    def _cut(self, target):
        points = []
        for p, direction, (low, high) in self.lines:
            bounds = interval(p, direction, [target], self.eps)
            if not bounds:
                continue
            low, high = max(low, bounds[0]), min(high, bounds[1])
            if high < low - self.eps:
                continue
            if not isfinite(low) or not isfinite(high):
                raise ValueError("Rotation opens the solid")
            for t in (low, high):
                q = add(p, scale(direction, t))
                if not any(max(abs(a-b) for a, b in zip(q, r)) <= self.eps for r in points):
                    points.append(q)

        faces = {}
        for index, (n, d) in enumerate([target, *self.fixed]):
            ids = [i for i, q in enumerate(points) if abs(dot(n, q)-d) <= self.eps]
            if len(ids) >= 3:
                faces[index] = polygon(points, ids, n)
        if 0 not in faces or len(faces) < 4:
            raise ValueError("No bounded solid with an active face")
        edges = [(a, b) for ids in faces.values() for a, b in zip(ids, ids[1:]+ids[:1])]
        directed = set(edges)
        if (len(edges) != len(directed) or any((b, a) not in directed for a, b in edges)
                or len(points) - len(edges)//2 + len(faces) != 2):
            raise ValueError("Degenerate solid boundary")
        return points, faces
