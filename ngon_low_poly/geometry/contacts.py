"""Local edge contacts shared by plane edits and endpoint fits."""
from bisect import bisect_left, bisect_right
from .limits import CONTACT, contact_radius
from mathutils import Vector
from .intersections import closest_intersection


def contact_point(edge, active, planes):
    """Stationary apex at which this edge can change its incident faces."""
    if not edge.is_manifold or any(len(v.link_faces) != 3 for v in edge.verts):
        return None
    fixed = {f for v in edge.verts for f in v.link_faces if f != active}
    if len(fixed) != 3:
        return None
    a, b, c = sorted(fixed, key=lambda f: f.index)
    if abs(a.normal.cross(b.normal).dot(c.normal)) < 1e-8:
        return None
    return Vector(closest_intersection(edge.verts[0].co, [planes[a], planes[b], planes[c]]))


def split_rim(layout, supports, target):
    """A reflex corner meets a nonincident edge, leaving two shrinking caps."""
    face = layout.faces[0]
    ring = layout.rings[0]
    if len(ring) < 5 or any(len(v.link_faces) != 3 for v in face.verts):
        return
    sides = [layout.face_ids[next(f for f in loop.edge.link_faces if f != face)]
             for loop in face.loops]
    if len(set(sides)) != len(sides):
        return
    base = layout.points
    n = Vector(target.normal)
    travel = target.offset - supports[0].offset
    if travel <= CONTACT:
        return
    reflex = [i for i, v in enumerate(ring)
              if (Vector(base[v])-Vector(base[ring[i-1]])).cross(
                  Vector(base[ring[(i+1)%len(ring)]])-Vector(base[v])).dot(n) < 0]
    if not reflex:
        return
    points = base.copy()
    try:
        for i,v in enumerate(ring):
            points[v] = closest_intersection(base[v], (target, supports[sides[i-1]], supports[sides[i]]))
    except ValueError:
        return
    for i in reflex:
        # Start the cycle at the corner. The hit edge must leave at least
        # two original vertices on each side of the pinch.
        cycle = ring[i:] + ring[:i]
        panels = sides[i:] + sides[:i]
        corner = cycle[0]
        for j in range(2, len(cycle)-2):
            wall = supports[panels[j]]
            a,b = cycle[j:j+2]
            start = Vector(base[corner])
            delta = Vector(points[corner])-start
            speed = Vector(wall.normal).dot(delta)
            if abs(speed) < CONTACT:
                continue
            t = (wall.offset - Vector(wall.normal).dot(start))/speed
            if not 0 < t < 1:
                continue
            hit = start + t*delta
            ends = [Vector(base[k]).lerp(Vector(points[k]),t) for k in (a,b)]
            if (hit-ends[0]).dot(hit-ends[1]) >= 0:
                continue
            trial = points.copy()
            loops = {k:list(r) for k,r in layout.rings.items()}
            x,y = len(trial),len(trial)+1
            try:
                trial[corner] = closest_intersection(hit, (wall,supports[panels[-1]],supports[panels[0]]))
                for side in (panels[-1],panels[0]):
                    trial.append(closest_intersection(hit, (wall,target,supports[side])))
                for side,after,extra in ((panels[j],b,[x,corner,y]),
                                         (panels[-1],corner,[x]), (panels[0],cycle[1],[y])):
                    loop = loops[side]
                    pos = loop.index(after)+1
                    loop[pos:pos] = extra
                loops[0] = list(cycle[1:j+1])+[y]
                loops[0,1] = list(cycle[j+1:])+[x]
                collapsed = {}
                for key,side in ((0,panels[0]), ((0,1),panels[-1])):
                    if len(loops[key]) != 3:
                        continue
                    u,v,w = loops[key]
                    if (Vector(trial[v])-Vector(trial[u])).dot(Vector(base[v])-Vector(base[u])) > 0:
                        continue
                    # Past its apex a triangle can regain positive area
                    # while all three of its edges run backwards.
                    other = panels[cycle.index(u)]
                    trial[u] = closest_intersection(base[u], (wall,supports[side],supports[other]))
                    collapsed.update({v:u,w:u})
                if collapsed:
                    compact(trial, loops, collapsed)
                if 0 not in loops and (0,1) in loops:
                    loops[0] = loops.pop((0,1))
                if 0 in loops:
                    yield trial, loops
            except ValueError:
                continue


def resolve_rim(faces, planes, target, groups, points, loops, secondary=None):
    """Exchange the shared plane pair on a verified crossing, in either direction."""
    active = faces[0]
    def support(face):
        return target if face == active else planes[face]

    used = set()
    collapsed = {}
    # An edge on the moving face becomes an outgoing edge after a flip.
    # Visit both kinds so a subsequent drag can reverse that transition.
    edges = dict.fromkeys(active.edges)
    edges.update(dict.fromkeys(e for v in active.verts for e in v.link_edges))
    # Two shortening edges can share a corner. Process the first contact
    # along a translation, independent of where the face loop starts.
    if secondary is None and tuple(target.normal) == tuple(planes[active].normal):
        def depth(edge):
            a, b = edge.verts
            if len(groups[a]) == len(groups[b]) == 1:
                i, j = next(iter(groups[a])), next(iter(groups[b]))
                if (Vector(points[j])-Vector(points[i])).dot(b.co-a.co) < 0:
                    apex = contact_point(edge, active, planes)
                    if apex is not None:
                        return abs(active.normal.dot(apex-active.verts[0].co))
            return float('inf')
        edges = sorted(edges, key=depth)
    for edge in edges:
        if (not edge.is_manifold or
                any(v in used or len(v.link_faces) != 3 or len(groups[v]) != 1
                    for v in edge.verts)):
            continue
        # A crease edit can also move one of the supposed fixed supports.
        if secondary is not None and any(secondary in v.link_faces for v in edge.verts):
            continue
        loop = edge.link_loops[0]
        a, b = loop.vert, loop.link_loop_next.vert
        i, j = next(iter(groups[a])), next(iter(groups[b]))
        delta = Vector(points[j])-Vector(points[i])
        if delta.length <= CONTACT:
            collapsed[j] = i
            used.update((a, b))
            continue
        if delta.dot(b.co-a.co) >= 0:
            continue
        first, second = loop.face, loop.link_loop_radial_next.face
        left, = set(a.link_faces) - {first, second}
        right, = set(b.link_faces) - {first, second}
        if left == right or min(len(first.verts), len(second.verts)) <= 3:
            continue
        apex = contact_point(edge, active, planes)
        if apex is None:
            continue
        before = active.normal.dot(apex - active.calc_center_median())
        after = Vector(target.normal).dot(apex) - target.offset
        if before * after > 0 and abs(before) > CONTACT:
            continue
        sides = (support(left), support(right))
        points[i] = closest_intersection(a.co, (support(first), *sides))
        points[j] = closest_intersection(b.co, (support(second), *sides))
        loops[faces.index(first)].remove(j)
        loops[faces.index(second)].remove(i)
        left_ring, right_ring = loops[faces.index(left)], loops[faces.index(right)]
        left_ring.insert(left_ring.index(i), j)
        right_ring.insert(right_ring.index(j), i)
        used.update((a, b))

    if collapsed:
        compact(points, loops, collapsed)



def follow_rim_contact(points, loops, original, supports, target):
    """Try a second exchange sharing a corner with a completed rim flip."""
    if not loops.get(0) or len(loops[0]) == len(original[0]):
        return
    rim = set(loops[0])
    exchanged = rim.symmetric_difference(original[0])
    changed = exchanged.copy()
    # Include the surviving endpoint of a vanished edge.
    for ring in (original[0], loops[0]):
        for j, v in enumerate(ring):
            if v in exchanged:
                changed.update((ring[j-1], ring[(j+1) % len(ring)]))
    incident = {}
    for k, ring in loops.items():
        for v in ring:
            incident.setdefault(v, set()).add(k)
    planes = dict(enumerate(supports))
    planes[0] = target
    candidates = []
    shrinking = len(rim) < len(original[0])
    for first, ring in loops.items():
        if len(ring) <= 3:
            continue
        for j, b in enumerate(ring):
            a = ring[j-1]
            if not ({a,b} & changed & rim) or len(incident[a]) != 3 or len(incident[b]) != 3:
                continue
            shared = incident[a] & incident[b]
            if len(shared) != 2 or first != min(shared) or (first == 0) != shrinking:
                continue
            second = max(shared)
            left, = incident[a]-shared
            right, = incident[b]-shared
            if len(loops[second]) <= 3 or set(loops[left]).intersection(loops[right]):
                continue
            sides = (planes[left], planes[right])
            trial = points.copy()
            try:
                trial[a] = closest_intersection(points[a], (planes[first], *sides))
                trial[b] = closest_intersection(points[b], (planes[second], *sides))
            except ValueError:
                continue
            result = {k: list(r) for k,r in loops.items()}
            result[first].remove(b)
            result[second].remove(a)
            result[left].insert(result[left].index(a), b)
            result[right].insert(result[right].index(b), a)
            travel = max((Vector(trial[i])-Vector(points[i])).length for i in (a, b))
            candidates.append((travel, trial, result))
    for _, trial, result in sorted(candidates, key=lambda item: item[0]):
        yield trial, result


def compact(points, loops, collapsed):
    """Coalesce neighboring loop entries and drop faces reduced to lines."""
    # When a triangular facet vanishes, its opposite corner can turn
    # into a redundant subdivision on the surviving two panels.
    candidates = set()
    for ring in loops.values():
        if len(ring) == 3 and len({collapsed.get(i, i) for i in ring}) < 3:
            candidates.update(set(ring) - collapsed.keys() - set(collapsed.values()))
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
    removed = set()
    for old in sorted(candidates):
        i = ids[old]
        panels = [ring for ring in loops.values() if i in ring]
        if len(panels) != 2 or min(map(len, panels)) < 4:
            continue
        pairs = [(r[r.index(i)-1], r[(r.index(i)+1) % len(r)]) for r in panels]
        a, b = pairs[0]
        if pairs[1] != (b, a) or any(a in r and b in r and
                (r[r.index(a)-1] == b or r[r.index(b)-1] == a) for r in loops.values()):
            continue
        ab = Vector(points[b]) - Vector(points[a])
        ap = Vector(points[i]) - Vector(points[a])
        if 0 < ap.dot(ab) < ab.length_squared and ab.cross(ap).length <= CONTACT * ab.length:
            # Compact once and reconsider the remaining candidates using
            # their original slots, without collapsing unrelated detail.
            for ring in panels:
                ring.remove(i)
            removed.add(i)
    if removed:
        remap = {i: j for j, i in enumerate(k for k in range(len(points)) if k not in removed)}
        points[:] = [points[i] for i in remap]
        for key, ring in loops.items():
            loops[key] = [remap[i] for i in ring]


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
        try:
            point = contact_point(edge, active, planes)
        except ValueError:
            # Nearly parallel supports can have no resolvable snap apex.
            # Actual topology transitions still require a validated fit.
            continue
        if point is not None:
            yield point


class SlideContacts:
    """Index vertex events once per drag and group coincident plane offsets."""

    def __init__(self, contacts):
        self.offsets = []
        self.groups = []
        for value, point in sorted(contacts, key=lambda pair: pair[0]):
            if not value:
                continue
            if (not self.offsets or value - self.offsets[-1] > CONTACT
                    or value * self.offsets[-1] < 0):
                self.offsets.append(value)
                self.groups.append([])
            self.groups[-1].append(point)

    def nearby(self, requested, radius, limit=8):
        # Bound the number of mesh trials by distinct planes. A row of
        # remote vertices at one height must not exhaust the trial budget.
        lo = bisect_left(self.offsets, requested-radius)
        hi = bisect_right(self.offsets, requested+radius)
        middle = bisect_left(self.offsets, requested, lo, hi)
        window = range(max(lo, middle-limit), min(hi, middle+limit))
        candidates = (i for i in window if self.offsets[i]*requested > 0)
        for i in sorted(candidates, key=lambda i: abs(self.offsets[i]-requested))[:limit]:
            yield self.offsets[i], self.groups[i]
