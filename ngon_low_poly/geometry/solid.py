"""Intersect a rotating half-space with a fixed convex solid."""
from itertools import combinations, islice
from math import atan2, floor, inf, isfinite
from .limits import CONTACT
from .planes import add, cross, dot, scale, unit


# Keep the scalar path for small corner fans. Blender ships NumPy, but
# importing it for a typical six-plane box costs more than the whole cut.
BATCH_THRESHOLD = 128


def plane_blocks(planes, points):
    """Bound temporary storage while evaluating signed distances."""
    import numpy as np

    coords = np.asarray(points, dtype=float).reshape(-1, 3)
    step = max(1, 262144 // max(len(points), 1))
    for start in range(0, len(planes), step):
        block = planes[start:start+step]
        normals = np.asarray([n for n, _ in block])
        offsets = np.asarray([d for _, d in block])
        yield start, np.einsum('ij,kj->ik', normals, coords) - offsets[:, None]


def supports_island(planes, verts, tolerance):
    if len(planes) < BATCH_THRESHOLD:
        return all(dot(n, v.co) <= d + tolerance for n, d in planes for v in verts)
    points = [tuple(v.co) for v in verts]
    return all(not (block > tolerance).any() for _, block in plane_blocks(planes, points))


def plane_members(planes, points, eps):
    if len(planes) < BATCH_THRESHOLD:
        for i, (n, d) in enumerate(planes):
            yield i, [j for j, p in enumerate(points) if abs(dot(n, p)-d) <= eps]
        return
    for start, block in plane_blocks(planes, points):
        for j, row in enumerate(abs(block) <= eps):
            yield start+j, row.nonzero()[0].tolist()


def unique_points(corners, eps):
    """Weld in input order using the same per-coordinate tolerance as clipping."""
    if len(corners) < BATCH_THRESHOLD or eps <= 0:
        points = []
        for q in corners:
            if not any(max(abs(a-b) for a, b in zip(q, r)) <= eps for r in points):
                points.append(q)
        return points
    cells = {}
    points = []
    for q in corners:
        x, y, z = (floor(t/eps) for t in q)
        nearby = (cells.get((i,j,k), ()) for i in range(x-1, x+2)
                  for j in range(y-1, y+2) for k in range(z-1, z+2))
        if any(max(abs(a-b) for a,b in zip(q,r)) <= eps for cell in nearby for r in cell):
            continue
        cells.setdefault((x,y,z), []).append(q)
        points.append(q)
    return points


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


def candidate_lines(planes, pairs):
    # Without the active plane some edges become rays. Cache them once
    # so each drag only has to cut the original solid by one plane.
    for a, b in combinations(planes, 2) if pairs is None else pairs:
        axis = cross(a.normal, b.normal)
        length2 = dot(axis, axis)
        if length2 < 1e-16:
            continue
        p = scale(cross(add(scale(b.normal, a.offset), scale(a.normal, -b.offset)),
                        axis), 1 / length2)
        yield p, unit(axis)


def clip_lines(lines, planes, eps):
    """Intersect candidate lines with all fixed half-spaces in bounded batches."""
    import numpy as np

    normals = np.array([n for n, _ in planes])
    offsets = np.array([d for _, d in planes])
    size = max(1, 131072 // len(planes))
    while batch := list(islice(lines, size)):
        origins, directions = zip(*batch)
        slopes = np.einsum('ij,kj->ik', directions, normals)
        gaps = offsets - np.einsum('ij,kj->ik', origins, normals)
        parallel = abs(slopes) < 1e-10
        outside = (parallel & (gaps < -eps)).any(axis=1)
        slopes[parallel] = 1
        t = gaps / slopes
        lo = np.where(slopes < 0, t, -np.inf).max(axis=1)
        hi = np.where((slopes > 0) & ~parallel, t, np.inf).min(axis=1)
        for i in np.flatnonzero(~outside & (hi-lo > eps)):
            yield (*batch[i], (float(lo[i]), float(hi[i])))


def boundary_lines(planes, eps, pairs=None):
    lines = candidate_lines(planes, pairs)
    if len(planes) >= BATCH_THRESHOLD:
        yield from clip_lines(lines, planes, eps)
        return
    for p, direction in lines:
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

    def support_offset(self, normal):
        """Furthest fixed corner, or infinity if removing the cap opens a ray."""
        far = -inf
        for p, direction, (low, high) in self.lines:
            slope = dot(normal, direction)
            t = high if slope >= 0 else low
            if not isfinite(t):
                return inf
            far = max(far, dot(normal, p) + t * slope)
        return far if isfinite(far) else inf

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
        corners = []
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
                corners.append(add(p, scale(direction, t)))

        points = unique_points(corners, self.eps)
        faces = {}
        planes = [target, *self.fixed]
        for index, ids in plane_members(planes, points, self.eps):
            if len(ids) >= 3:
                faces[index] = polygon(points, ids, planes[index][0])
        if 0 not in faces or len(faces) < 4:
            raise ValueError("No bounded solid with an active face")
        edges = [(a, b) for ids in faces.values() for a, b in zip(ids, ids[1:]+ids[:1])]
        directed = set(edges)
        if (len(edges) != len(directed) or any((b, a) not in directed for a, b in edges)
                or len(points) - len(edges)//2 + len(faces) != 2):
            raise ValueError("Degenerate solid boundary")
        return points, faces
