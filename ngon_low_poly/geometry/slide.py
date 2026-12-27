"""Clip the connected part swept by a sliding plane, keeping remote geometry."""
from .limits import CONTACT
from .planes import dot, cross


def rings(links):
    """Extract disjoint oriented boundaries without bridging empty space."""
    while links:
        start = next(iter(links))
        ring = [start]
        while True:
            nxt = links.pop(ring[-1], None)
            if nxt is None:
                raise ValueError("Open or branched cut boundary")
            if nxt == start:
                break
            ring.append(nxt)
        if len(ring) < 3:
            raise ValueError("Collapsed cut boundary")
        yield ring


def clip_slide(faces, seeds, target, cap, sign=-1, coords=None, *, local_slide=False):
    def co(v):
        return v.co if coords is None else coords[v]

    def gap(v):
        return sign * (dot(target.normal, co(v)) - target.offset)

    # Flood only from the edited feature, not from unrelated vertices on
    # the same side of the infinite plane.
    removed = set(seeds)
    if local_slide:
        origin_gap = min(gap(v) for v in removed)
    stack = list(removed)
    visited = set()
    while stack:
        v = stack.pop()
        for edge in v.link_edges:
            other = edge.other_vert(v)
            if other not in removed and gap(other) <= CONTACT:
                removed.add(other)
                stack.append(other)
        # In a concave n-gon two separated runs of boundary vertices
        # can be connected through the swept interior of the polygon.
        for face in v.link_faces:
            if len(face.verts) < 5 or face in visited:
                continue
            direction = cross(face.normal, target.normal)
            hits = []
            for edge in face.edges:
                a, b = sorted(edge.verts, key=gap)
                if gap(a) <= CONTACT < gap(b):
                    point = co(a).lerp(co(b), gap(a)/(gap(a)-gap(b)))
                    hits.append((dot(point, direction), a))
            hits.sort(key=lambda hit: hit[0])
            for (_, a), (_, b) in zip(hits[::2], hits[1::2]):
                if (a in removed) != (b in removed):
                    other = b if a in removed else a
                    removed.add(other)
                    stack.append(other)
            if all(a in removed for _, a in hits):
                visited.add(face)

    # A flood through a saddle can escape over a ridge into a different
    # lobe. A local slide must not consume geometry above its start plane.
    if local_slide and any(gap(v) < origin_gap - CONTACT for v in removed):
        raise ValueError("Slide would cut a surrounding feature")

    points, ids, loops, links = [], {}, {}, {}

    def index(key, co):
        if key not in ids:
            ids[key] = len(points)
            points.append(co)
        return ids[key]

    for i, face in enumerate(faces):
        if i == cap:
            continue
        polygon, crossing = [], []
        for loop in face.loops:
            a, b = loop.vert, loop.link_loop_next.vert
            if a not in removed:
                polygon.append(index(a, co(a)))
            if (a in removed) != (b in removed):
                inside = a if a in removed else b
                if abs(gap(inside)) <= CONTACT:
                    # Coalesce all crossings at an exact vertex event.
                    p = index(inside, co(inside))
                else:
                    fraction = gap(a) / (gap(a) - gap(b))
                    p = index(loop.edge, co(a).lerp(co(b), fraction))
                polygon.append(p)
                crossing.append(p)
        if not polygon:
            continue
        if len(crossing) > 2:
            # Pair crossings along the line of intersection, not in loop
            # order. A concave polygon may have several retained fragments.
            direction = cross(face.normal, target.normal)
            hits = set(crossing)
            paths = {a:b for a,b in zip(polygon, polygon[1:] + polygon[:1])
                     if a not in hits or b not in hits}
            crossing.sort(key=lambda j: dot(direction, points[j]))
            for a, b in zip(crossing[::2], crossing[1::2]):
                if a in paths:
                    a, b = b, a
                if a in paths or b not in paths:
                    raise ValueError("Ambiguous cut at a concave corner")
                paths[a] = b
                links[b] = a
            for part, ring in enumerate(rings(paths)):
                loops[(i, part) if part else i] = ring
            continue
        if crossing and crossing[0] == crossing[1]:
            polygon.remove(crossing[0])
        elif crossing:
            a, b = crossing
            if polygon[(polygon.index(a)+1) % len(polygon)] == b:
                links[b] = a
            else:
                links[a] = b
        if len(polygon) >= 3:
            loops[i] = polygon

    if len(links) < 3:
        raise ValueError("No closed cut boundary")
    for part, ring in enumerate(rings(links)):
        loops[(cap, part) if part else cap] = ring
    return points, loops
