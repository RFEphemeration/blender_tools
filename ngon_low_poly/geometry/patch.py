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

    def rebuild(self, planes, target, secondary=None, *, alternate=None):
        active = self.faces[0]
        points = self.points.copy()
        groups = self.groups.copy()
        loops = {i: list(ring) for i, ring in self.rings.items()}
        moving = dict.fromkeys(active.verts, active)
        if secondary is not None:
            for v in secondary.verts:
                moving.setdefault(v, secondary)
        for v, face in moving.items():
            support = target if face == active else planes[face]
            corners = corner_points(v, face, support, planes)
            if v == alternate:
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
                ring[i:i+1] = chain(children, set(loop.link_loop_prev.edge.link_faces),
                                    set(loop.edge.link_faces))
        resolve_rim(self.faces, planes, target, groups, points, loops, secondary)
        return points, loops
