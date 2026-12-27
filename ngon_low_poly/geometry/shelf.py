"""Continue a supported sweep from its final valid cross section."""
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from .replacement import Replacement
from .limits import PLANAR
from .planes import Plane
from .intersections import closest_intersection


def retract(session, distance):
    """Recognize a straight, constant-height shelf without storing undo data."""
    cap = session.faces[0]
    n = cap.normal
    sides = {f for e in cap.edges for f in e.link_faces if f != cap}
    if len(sides) != len(cap.edges):
        return
    # Very thin full shelves can have noisy quad normals. Recognize
    # straight sides from their endpoint offsets instead.
    def wall(face):
        if len(face.verts) != 4:
            return False
        if abs(n.dot(face.normal)) < PLANAR:
            return True
        rails = [e for e in face.edges if sum(v in cap.verts for v in e.verts) == 1]
        # Partial walls can have slanted rails even when their plane
        # contains the sweep direction. Test drift across the actual depth.
        return len(rails) == 2 and all(abs(n.dot(face.normal)) * e.calc_length() < PLANAR
                                       for e in rails)

    walls = {f for f in sides if wall(f)}
    if not walls:
        # Two inclined walls can meet at a shared rail. The vertex at
        # its base also belongs to both original supporting panels.
        for v in cap.verts:
            pair = sides.intersection(v.link_faces)
            if len(pair) != 2 or any(len(g.verts) != 4 for g in pair):
                continue
            rail = next((e for e in v.link_edges if e not in cap.edges), None)
            if not rail or len(rail.other_vert(v).link_edges) < 4:
                continue
            heights = [(w.co-v.co).dot(n) for g in pair for w in g.verts if w not in cap.verts]
            if heights and max(heights)-min(heights) <= PLANAR:
                walls = pair
                break
        if not walls:
            return
    # Very narrow or adjusted walls may have an oblique normal. Their
    # opposite edge still lies on the same base plane as the other walls.
    depths = [(v.co-cap.verts[0].co).dot(n) for f in walls for v in f.verts if v not in cap.verts]
    if depths and max(depths)-min(depths) <= PLANAR:
        for face in sides-walls:
            outer = [v for v in face.verts if v not in cap.verts]
            if len(face.verts) == 4 and len(outer) == 2 and all(
                    abs((v.co-cap.verts[0].co).dot(n)-depths[0]) <= PLANAR for v in outer):
                walls.add(face)
    rim = {}
    for v in cap.verts:
        if walls.isdisjoint(v.link_faces):
            continue
        edges = [e for e in v.link_edges if e not in cap.edges]
        if len(edges) != 1:
            return
        rim[v] = edges[0].other_vert(v)
    # Two adjoining walls retain both original sides at the base.
    if any(len(b.link_edges) < 4 and len(walls.intersection(a.link_faces)) == 2
           for a, b in rim.items()):
        return
    heights = [(b.co-a.co).dot(n) for a,b in rim.items()]
    height = sum(heights)/len(heights)
    if abs(height) < PLANAR or height * distance <= 0 or abs(distance)+PLANAR < abs(height):
        return
    if any(abs(h-height) > PLANAR for h in heights) or len(set(rim.values())) != len(rim):
        return
    if walls == sides and any((b.co-a.co-height*n).length > PLANAR for a,b in rim.items()):
        return
    # Only wall endpoints were duplicated. Other corners slid along their
    # original supports, so intersect them with the shelf's base plane.
    base = session.supports[0].translated(height)
    restored = {}
    for v in cap.verts:
        if v not in rim:
            restored[v] = closest_intersection(v.co, [base, *(session.planes[f]
                                               for f in v.link_faces if f != cap)])
    remaining = [f for f in session.faces if f not in walls]
    if len(remaining) < 4:
        return
    # Reconstruct the rim in isolation, then continue through ordinary
    # plane intersections. Keep source keys for attribute transfer.
    import bmesh
    bm = bmesh.new()
    try:
        verts = {v: bm.verts.new(restored.get(v, v.co)) for v in session.verts if v not in rim}
        src = {}
        for face in remaining:
            ring = list(dict.fromkeys(verts[rim.get(v, v)] for v in face.verts))
            if len(ring) < 3:
                return
            f = bm.faces.new(ring)
            src[f] = session.layout.face_ids[face]
        bm.normal_update()
        bm.faces.index_update()
        trial = type(session)(bm, next(iter(src)))
        if abs(distance-height) < PLANAR:
            result = src
        else:
            _, generated = trial.rebuild_translation(trial.supports[0].translated(distance-height), distance-height)
            result = {f: src[trial.faces[k]] for k, f in generated.items() if isinstance(k, int)}
            if len(result) != len(generated):
                return
        # A reconstructed plane has gone through two float32 round trips.
        # Coalesce only near-zero edges touching the returning cap.
        returning = next(f for f, key in result.items() if key == 0)
        aliases = {}
        for v in returning.verts:
            for edge in v.link_edges:
                if edge.calc_length() < PLANAR * .25:
                    a, b = edge.verts
                    aliases[b] = a
        ids = {}
        loops = {k: list(dict.fromkeys(ids.setdefault(aliases.get(v, v), len(ids)) for v in f.verts))
                 for f, k in result.items()}
        planes = {k: session.supports[k] for k in loops}
        planes[0] = planes[0].translated(distance)
        return session.stage(Replacement([v.co.copy() for v in ids], loops, planes, set(loops)))
    finally:
        bm.free()


def cap_neighbors(rings):
    """The neighboring panel traverses the common edge backwards."""
    cap = rings[0]
    sides = {(a, ring[i-1]): k for k, ring in rings.items() if k != 0
             for i, a in enumerate(ring)}
    try:
        return [sides[cap[j-1], b] for j, b in enumerate(cap)]
    except KeyError:
        raise ValueError("Open shelf boundary") from None


def inclined_pair(points, rings, supports, target, adjacent, guides, edges, walls, j, offset):
    """Keep both outside supports by tilting a pair of adjoining walls together."""
    cap = rings[0]
    n = Vector(target.normal)
    size = len(cap)
    pair = (j, (j+1) % size)

    def section(slope):
        planes = guides.copy()
        for i in pair:
            planes[i] = Plane.through(Vector(walls[i].normal) + slope*n, points[cap[i]])
        positions = [Vector(closest_intersection(points[v], (target, planes[i], planes[(i+1)%size])))
                     for i, v in enumerate(cap)]
        return positions, {i: planes[i] for i in pair}

    # On the target plane the two lines translate by slope * offset.
    # Every signed edge length is affine in that single parameter.
    flat, _ = section(0)
    tilted, _ = section(1)
    low, high = -3., 3.
    for i, edge in enumerate(edges):
        direction = edge.normalized()
        start = (flat[i]-flat[i-1]).dot(direction)
        rate = (tilted[i]-tilted[i-1]).dot(direction) - start
        minimum = max(2*PLANAR, .08*offset)
        if abs(rate) < PLANAR*.1:
            if start < minimum:
                return
        elif rate > 0:
            low = max(low, (minimum-start)/rate)
        else:
            high = min(high, (minimum-start)/rate)
    if low > high or low <= 0 <= high:
        return
    positions, chosen = section(low if low > 0 else high)
    if any((p-points[v]).length > 4*offset for p,v in zip(positions,cap)):
        return
    return build_shelf(points, rings, supports, target, adjacent, positions, chosen)


def local_shelves(points, rings, supports, offset, target):
    """Try the fewest walls first, continuing all other supports."""
    from functools import lru_cache
    from heapq import heappop, heappush

    cap = rings[0]
    size = len(cap)
    n = Vector(target.normal)
    adjacent = cap_neighbors(rings)
    guides = [supports[k[0] if isinstance(k, tuple) else k] for k in adjacent]
    edges = [points[b]-points[cap[j-1]] for j, b in enumerate(cap)]
    outward = n if offset > 0 else -n
    walls = [Plane.through(edge.cross(outward), points[b]) for edge, b in zip(edges, cap)]

    @lru_cache(None)
    def corner(j, left, right):
        k = (j+1) % size
        original = points[cap[j]]
        if left and right:
            return original + offset*n
        planes = (target, walls[j] if left else guides[j], walls[k] if right else guides[k])
        try:
            return Vector(closest_intersection(original, planes))
        except ValueError:
            return None

    pending = [(0, 0, ())]
    seen = {()}
    # Each rim edge depends on just three choices. When it reverses,
    # changing more distant edges cannot repair it. Bound work per sample.
    for _ in range(64):
        if not pending:
            break
        _, _, keys = heappop(pending)
        chosen = set(keys)
        if offset > 0 and len(keys) == 2:
            a, b = keys
            if (a+1) % size == b or (b+1) % size == a:
                first = a if (a+1) % size == b else b
                try:
                    candidate = inclined_pair(points, rings, supports, target, adjacent,
                                              guides, edges, walls, first, offset)
                    if candidate:
                        yield candidate
                except ValueError:
                    pass
        positions = [corner(j, j in chosen, (j+1) % size in chosen) for j in range(size)]
        for j, point in enumerate(positions):
            if point is None or (point-points[cap[j]]).length > 5*abs(offset):
                retry = (j, (j+1) % size)
                break
            if positions[j-1] is not None and (point-positions[j-1]).dot(edges[j]) <= 0:
                retry = ((j-1) % size, j, (j+1) % size)
                break
        else:
            if chosen:
                try:
                    yield build_shelf(points, rings, supports, target, adjacent, positions,
                                      {j: walls[j] for j in chosen})
                except ValueError:
                    pass
            retry = range(size)
        for j in retry:
            if j in chosen or abs(n.dot(Vector(guides[j].normal))) * abs(offset) < PLANAR * .25:
                continue
            extra = chosen | {j}
            key = tuple(sorted(extra))
            if len(key) == size or key in seen:
                continue
            seen.add(key)
            runs = sum((k-1) % size not in extra for k in extra)
            heappush(pending, (len(key), runs, key))


def extend(points, rings, supports, offset, target):
    """Full straight shelf when local walls cannot fit."""
    cap = rings[0]
    n = Vector(target.normal)
    adjacent = cap_neighbors(rings)
    walls = {}
    for j, side in enumerate(adjacent):
        plane = supports[side[0] if isinstance(side, tuple) else side]
        if abs(n.dot(Vector(plane.normal))) * abs(offset) >= PLANAR * .25:
            walls[j] = None
    positions = [points[i]+offset*n for i in cap]
    return build_shelf(points, rings, supports, target, adjacent, positions, walls, full=True)


def build_shelf(points, rings, supports, target, adjacent, positions, walls, full=False):
    points = list(points)
    loops = rings.copy()
    for k in set(adjacent):
        loops[k] = list(rings[k])
    planes = {}
    cap = loops[0]
    moved = {}
    for j, i in enumerate(cap):
        if full or j in walls or (j+1) % len(cap) in walls:
            moved[i] = len(points)
            points.append(positions[j])
        else:
            moved[i] = i
            points[i] = positions[j]
    loops[0] = [moved[i] for i in cap]
    planes[0] = target
    for j, b in enumerate(cap):
        a = cap[j-1]
        if j in walls:
            key = (0, j+1)
            while key in loops:
                key = (0, key[1]+len(cap))
            loops[key] = [a, b, moved[b], moved[a]]
            planes[key] = walls[j]
        else:
            ring = loops[adjacent[j]]
            pos = ring.index(a)
            ring[pos:pos] = [moved[i] for i in (b, a) if moved[i] != i]
    # Reject collisions in the moving rim before building a whole-island BVH.
    # A surviving candidate still gets the full, unchanged intersection test.
    if len(loops) > 4*len(cap):
        local = dict.fromkeys([*planes, *adjacent])
        check_overlaps(points, [loops[k] for k in local])
    planes.update({k: supports[k[0] if isinstance(k, tuple) else k] for k in rings if k != 0})
    return checked_shelf(points, loops, planes)


def checked_shelf(points, loops, planes):
    check_overlaps(points, list(loops.values()))
    return Replacement(points, loops, planes, set(loops))


def check_overlaps(points, polygons):
    tree = BVHTree.FromPolygons(points, polygons)
    for i, j in tree.overlap(tree):
        if i != j and set(polygons[i]).isdisjoint(polygons[j]):
            raise ValueError("Shelf intersects another panel")
