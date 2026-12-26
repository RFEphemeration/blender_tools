"""Local edge contacts shared by plane edits and endpoint fits."""
from .limits import CONTACT, SHORT_EDGE, contact_radius
from mathutils import Vector
from .intersections import closest_intersection


def resolve_rim(faces, planes, target, groups, points, loops):
    """Exchange the shared plane pair when a short rim edge passes through zero."""
    active = faces[0]
    used = set()
    collapsed = {}
    for loop in active.loops:
        edge = loop.edge
        a, b = loop.vert, loop.link_loop_next.vert
        if (not edge.is_manifold or
                any(v in used or len(v.link_faces) != 3 or len(groups[v]) != 1
                    for v in (a, b))):
            continue
        i, j = next(iter(groups[a])), next(iter(groups[b]))
        delta = Vector(points[j])-Vector(points[i])
        if delta.length <= CONTACT:
            collapsed[j] = i
            used.update((a, b))
            continue
        if edge.calc_length() > SHORT_EDGE or delta.dot(b.co-a.co) >= 0:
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

    if collapsed:
        compact(points, loops, collapsed)


def compact(points, loops, collapsed):
    """Coalesce neighboring loop entries and drop faces reduced to lines."""
    keep = [i for i in range(len(points)) if i not in collapsed]
    ids = {old: new for new, old in enumerate(keep)}
    for key, ring in list(loops.items()):
        mapped = [ids[collapsed.get(i, i)] for i in ring]
        result = [v for i, v in enumerate(mapped) if v != mapped[i-1]]
        if len(result) < 3:
            del loops[key]
        elif len(set(result)) != len(result):
            raise ValueError("Collapse would pinch a polygon")
        else:
            loops[key] = result
    points[:] = [points[i] for i in keep]


def short_neighbors(active, moves, limit):
    """Choose one surviving endpoint per short external edge, without chains."""
    result = {}
    for v in active.verts:
        for edge in v.link_edges:
            other = edge.other_vert(v)
            if (other not in moves and edge.is_manifold
                    and edge.calc_length() < contact_radius(limit)):
                if other in result and result[other] != v:
                    raise ValueError("Ambiguous corner collapse")
                result[other] = v
    return result


def alternate_split(vertex, active, target, planes, corners):
    """Try the other diagonal of a four-plane fan after a failed fit."""
    if len(corners) != 2:
        return corners
    common = corners[0][1] & corners[1][1]
    other = set(vertex.link_faces) - common
    if len(common) != 2 or len(other) != 2:
        return corners
    result = []
    for face in sorted(common, key=lambda f: f.index):
        group = other | {face}
        supports = [target if f == active else planes[f] for f in sorted(group, key=lambda f: f.index)]
        result.append((closest_intersection(vertex.co, supports), group))
    return result


def rim_contacts(active, planes):
    """Vertices exposed when a translating rim edge shrinks to a point."""
    for edge in active.edges:
        if not edge.is_manifold or any(len(v.link_faces) != 3 for v in edge.verts):
            continue
        fixed = {f for v in edge.verts for f in v.link_faces if f != active}
        if len(fixed) != 3:
            continue
        a, b, c = sorted(fixed, key=lambda f: f.index)
        if abs(a.normal.cross(b.normal).dot(c.normal)) < 1e-8:
            continue
        yield Vector(closest_intersection(edge.verts[0].co, [planes[a], planes[b], planes[c]]))
