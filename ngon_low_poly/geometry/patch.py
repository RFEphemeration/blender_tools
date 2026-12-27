"""Rebuild a face's corner fans without imposing global convexity."""
from functools import lru_cache
from math import dist
from .limits import CONTACT, PLANAR
from .contacts import resolve_rim, alternate_split
from .intersections import closest_intersection
from .planes import dot, add, scale, cross
from .solid import boundary_lines


class CornerFanError(ValueError):
    """The incident planes cannot be reconnected into a unique fan."""


def fan_choices(vertex, active, target, planes):
    """Cut consecutive rays or keep a block of panels at the old apex."""
    loop = next(l for l in active.loops if l.vert == vertex)
    fixed = []
    for _ in range(len(vertex.link_faces)-1):
        loop = loop.link_loop_prev.link_loop_radial_next
        fixed.append(loop.face)

    @lru_cache(None)
    def intersection(a, b):
        return closest_intersection(vertex.co, (target, planes[a], planes[b]))

    # The two extremes are full truncation and extension of the two
    # bordering panels. A saddle may need a mixture of the two.
    count = len(fixed)
    skips = [0, count-2, *range(1, count-2)]
    for skip in skips:
        for i in range(count-skip-1 if skip else 1):
            sides = fixed[:i+1] + fixed[i+1+skip:]
            try:
                corners = [(intersection(a, b), {active, a, b})
                           for a, b in zip(sides, sides[1:])]
            except ValueError:
                continue
            if skip:
                corners.append((tuple(vertex.co), set(fixed[i:i+skip+2])))
            yield corners


def fan_cost(vertex, corners):
    """Rank locally simple paths first. Final validation uses the entire island."""
    from mathutils.geometry import intersect_line_line_2d
    crossings = 0
    for loop in vertex.link_loops:
        children = {i: fs for i, (_, fs) in enumerate(corners) if loop.face in fs}
        path = chain(children, set(loop.link_loop_prev.edge.link_faces), set(loop.edge.link_faces))
        if len(path) == 1:
            continue
        points = [loop.link_loop_prev.vert.co, *(corners[i][0] for i in path),
                  loop.link_loop_next.vert.co]
        axis = max(range(3), key=lambda i: abs(loop.face.normal[i]))
        flat = [(p[(axis+1)%3], p[(axis+2)%3]) for p in points]
        for i in range(len(flat)-1):
            for j in range(i+2, len(flat)-1):
                if intersect_line_line_2d(flat[i], flat[i+1], flat[j], flat[j+1]) is not None:
                    crossings += 1
    return crossings, sum(dist(p, vertex.co)**2 for p, _ in corners)


def trim_options(active, target, planes):
    from itertools import islice
    options = {}
    for v in active.verts:
        if len(v.link_faces) < 4 or not all(e.is_manifold for e in v.link_edges):
            continue
        if abs(dot(target.normal, v.co)-target.offset) <= CONTACT:
            continue
        choices = islice(fan_choices(v, active, target, planes), 32)
        best = min(choices, key=lambda c: fan_cost(v, c), default=None)
        if best:
            options[v] = best
    return options


def split_fan(vertex, active, target, planes):
    """Triangulate the cyclic list of incident planes, not the mesh faces.

    Each triangle in this dual polygon represents a new corner shared by
    three planes. A diagonal represents an edge between two new corners.
    No common interior half-space is required at a saddle.
    """
    ring = []
    loop = next(l for l in active.loops if l.vert == vertex)
    while loop.face not in ring:
        ring.append(loop.face)
        loop = loop.link_loop_prev.link_loop_radial_next
    if len(ring) != len(vertex.link_faces):
        raise ValueError("Could not order the incident faces")
    supports = [target if f == active else planes[f] for f in ring]

    @lru_cache(None)
    def solve(i, j):
        if j == i + 1:
            return 0.0, ()
        best = (float('inf'), ())
        for k in range(i + 1, j):
            a, b, c = supports[i], supports[k], supports[j]
            if abs(dot(a.normal, cross(b.normal, c.normal))) < 1e-8:
                continue
            q = closest_intersection(vertex.co, (a, b, c))
            left, before = solve(i, k)
            right, after = solve(k, j)
            cost = left + right + dist(q, vertex.co)**2
            if cost < best[0]:
                corner = (q, {ring[i], ring[k], ring[j]})
                best = cost, before + (corner,) + after
        return best

    _, corners = solve(0, len(ring)-1)
    if not corners:
        raise CornerFanError("No compatible intersection across the corner fan")
    # Several stationary planes can still meet at the original apex.
    result = []
    for co, incident in corners:
        for q, group in result:
            if dist(co, q) < CONTACT and len(incident & group) >= 2:
                group.update(incident)
                break
        else:
            result.append((co, incident))
    return result


def corner_points(vertex, active, target, planes):
    fixed = {f: planes[f] for f in vertex.link_faces if f != active}
    try:
        q = closest_intersection(vertex.co, [target, *fixed.values()], CONTACT)
        return [(q, set(vertex.link_faces))]
    except ValueError:
        if not all(e.is_manifold for e in vertex.link_edges):
            raise ValueError("Cannot split an open corner")

    # A locally convex corner may belong to a globally concave object.
    # The fixed planes define rays from the old apex. The moving plane
    # either cuts across the rays or exposes the apex as a stationary point.
    for edge in vertex.link_edges:
        pt = edge.other_vert(vertex).co
        if any(dot(n, pt) > d + PLANAR for n, d in fixed.values()):
            return split_fan(vertex, active, target, planes)
    result = []
    if dot(target.normal, vertex.co) < target.offset - CONTACT:
        result.append((tuple(vertex.co), set(fixed)))
    for p, axis, (lo, hi) in boundary_lines(list(fixed.values()), CONTACT):
        slope = dot(target.normal, axis)
        if abs(slope) < 1e-9:
            continue
        t = (target.offset - dot(target.normal, p)) / slope
        if lo - CONTACT <= t <= hi + CONTACT:
            q = add(p, scale(axis, t))
            incident = {f for f, (n, d) in fixed.items() if abs(dot(q, n)-d) < CONTACT}
            if len(incident) >= 2 and not any(incident | {active} == s for _, s in result):
                result.append((q, incident | {active}))
    if not result:
        return split_fan(vertex, active, target, planes)
    return result


def chain(children, incoming, outgoing):
    if len(children) == 1:
        return list(children)
    def unique(options):
        if len(options) != 1:
            raise CornerFanError("Cannot reconnect the split corner unambiguously")
        return options[0]
    start = unique([i for i, fs in children.items() if incoming <= fs])
    end = unique([i for i, fs in children.items() if outgoing <= fs])
    path = [start]
    while path[-1] != end:
        adjacent = unique([i for i, fs in children.items()
                           if i not in path and len(fs & children[path[-1]]) >= 2])
        path.append(adjacent)
    return path


class CornerLayout:
    """Original island connectivity, shared by all samples of one drag."""

    def __init__(self, faces):
        self.faces = faces
        self.face_ids = {f: i for i, f in enumerate(faces)}
        self.ids = {}
        self.rings = {}
        for i, face in enumerate(faces):
            self.rings[i] = tuple(self.ids.setdefault(v, len(self.ids)) for v in face.verts)
        self.points = [tuple(v.co) for v in self.ids]
        self.groups = {v: (i,) for v, i in self.ids.items()}

    def only_active_moved(self, points, loops):
        # rebuild() shares the original immutable tuples for fixed corners.
        return (len(points) == len(self.points) and len(loops) == len(self.rings)
                and all(tuple(loops.get(i, ())) == ring for i, ring in self.rings.items())
                and all(p is self.points[i] or i in self.rings[0]
                        for i, p in enumerate(points)))

    def rebuild(self, planes, target, secondary=None, *, alternate=(), trims=None, region=None):
        active = self.faces[0]
        points = self.points.copy()
        groups = self.groups.copy()
        loops = {i: list(ring) for i, ring in self.rings.items()}
        moving = dict.fromkeys(active.verts, active)
        if region is not None:
            moving = {v: next(iter(v.link_faces)) for v in region}
        if secondary is not None:
            for v in secondary.verts:
                moving.setdefault(v, secondary)
        # Alternate diagonals change connectivity, not the original
        # intersections. Share only within one immutable target sample.
        if not alternate or getattr(self, '_sample', None) is not target:
            self._sample, self._corners = target, {}
        for v, face in moving.items():
            support = target if face == active else planes[face]
            override = trims.get(v) if trims else None
            corners = override or self._corners.get(v)
            if region is not None:
                try:
                    point = closest_intersection(region[v], [planes[g] for g in v.link_faces])
                    corners = [(point, set(v.link_faces))]
                except ValueError:
                    if not all(e.is_manifold for e in v.link_edges):
                        raise
                    corners = split_fan(v, face, support, planes)
            if not corners:
                corners = corner_points(v, face, support, planes)
                if secondary is None:
                    self._corners[v] = corners
            if not override and v in alternate:
                corners = alternate_split(v, active, target, planes, corners)
            # Keep the original point slot. Only new children need extra
            # storage and only their incident rings need a fan traversal.
            first = self.ids[v]
            points[first] = corners[0][0]
            if len(corners) == 1:
                continue
            children = {first: corners[0][1]}
            for co, incident in corners[1:]:
                children[len(points)] = incident
                points.append(co)
            groups[v] = children
            for loop in v.link_loops:
                ring = loops[self.face_ids[loop.face]]
                i = ring.index(first)
                sector = ({j: fs for j, fs in children.items() if loop.face in fs}
                          if trims else children)
                ring[i:i+1] = chain(sector, set(loop.link_loop_prev.edge.link_faces),
                                    set(loop.edge.link_faces))
        if region is None:
            resolve_rim(self.faces, planes, target, groups, points, loops, secondary)
        return points, loops
