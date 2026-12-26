"""Rebuild a face's corner fans without imposing global convexity."""
from functools import lru_cache
from math import dist
from mathutils import Vector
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
            if dist(co, q) < 1e-6 and len(incident & group) >= 2:
                group.update(incident)
                break
        else:
            result.append((co, incident))
    return result


def corner_points(vertex, active, target, planes):
    fixed = {f: planes[f] for f in vertex.link_faces if f != active}
    try:
        q = closest_intersection(vertex.co, [target, *fixed.values()], 1e-6)
        return [(q, set(vertex.link_faces))]
    except ValueError:
        if not all(e.is_manifold for e in vertex.link_edges):
            raise ValueError("Cannot split an open corner")

    # A locally convex corner may belong to a globally concave object.
    # The fixed planes define rays from the old apex. The moving plane
    # either cuts across the rays or exposes the apex as a stationary point.
    for edge in vertex.link_edges:
        pt = edge.other_vert(vertex).co
        if any(dot(n, pt) > d + 1e-5 for n, d in fixed.values()):
            return split_fan(vertex, active, target, planes)
    result = []
    if dot(target.normal, vertex.co) < target.offset - 1e-6:
        result.append((tuple(vertex.co), set(fixed)))
    for p, axis, (lo, hi) in boundary_lines(list(fixed.values()), 1e-6):
        slope = dot(target.normal, axis)
        if abs(slope) < 1e-9:
            continue
        t = (target.offset - dot(target.normal, p)) / slope
        if lo - 1e-6 <= t <= hi + 1e-6:
            q = add(p, scale(axis, t))
            incident = {f for f, (n, d) in fixed.items() if abs(dot(q, n)-d) < 1e-6}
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


def rebuild(faces, planes, target, secondary=None):
    active = faces[0]
    points, groups, loops = [], {}, {}
    for index, face in enumerate(faces):
        ids = []
        for loop in face.loops:
            v = loop.vert
            if v not in groups:
                if active in v.link_faces:
                    corners = corner_points(v, active, target, planes)
                elif secondary is not None and secondary in v.link_faces:
                    corners = corner_points(v, secondary, planes[secondary], planes)
                else:
                    corners = [(tuple(v.co), set(v.link_faces))]
                groups[v] = {}
                for co, incident in corners:
                    groups[v][len(points)] = incident
                    points.append(co)
            ids.extend(chain(groups[v], set(loop.link_loop_prev.edge.link_faces),
                             set(loop.edge.link_faces)))
        loops[index] = ids
    reconnect_crossed_edges(faces, planes, target, groups, points, loops)
    return points, loops


def reconnect_crossed_edges(faces, planes, target, groups, points, loops):
    """Exchange the shared plane pair when a short rim edge passes through zero."""
    active = faces[0]
    used = set()
    for loop in active.loops:
        edge = loop.edge
        a, b = loop.vert, loop.link_loop_next.vert
        if (not edge.is_manifold or edge.calc_length() > 1e-5 or
                any(v in used or len(v.link_faces) != 3 or len(groups[v]) != 1
                    for v in (a, b))):
            continue
        i, j = next(iter(groups[a])), next(iter(groups[b]))
        if (Vector(points[j])-Vector(points[i])).dot(b.co-a.co) >= 0:
            continue
        opposite = loop.link_loop_radial_next.face
        left, = set(a.link_faces) - {active, opposite}
        right, = set(b.link_faces) - {active, opposite}
        if left == right or min(len(active.verts), len(opposite.verts)) <= 3:
            continue
        # The opposing corner stays at the intersection of its three
        # stationary planes. The new edge runs between the two side panels.
        sides = (planes[left], planes[right])
        points[i] = closest_intersection(a.co, (target, *sides))
        points[j] = closest_intersection(b.co, (planes[opposite], *sides))
        loops[0].remove(j)
        loops[faces.index(opposite)].remove(i)
        first, second = loops[faces.index(left)], loops[faces.index(right)]
        first.insert(first.index(i), j)
        second.insert(second.index(j), i)
        used.update((a, b))
