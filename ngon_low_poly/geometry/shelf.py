"""Continue a supported sweep from its final valid cross section."""
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from .replacement import Replacement
from .limits import PLANAR


def retract(session, distance):
    """Recognize a straight, constant-height shelf without storing undo data."""
    cap = session.faces[0]
    n = cap.normal
    walls = {f for e in cap.edges for f in e.link_faces if f != cap}
    if len(walls) != len(cap.verts) or any(len(f.verts) != 4 for f in walls):
        return
    rim = {}
    for v in cap.verts:
        edges = [e for e in v.link_edges if e not in cap.edges]
        if len(edges) != 1:
            return
        rim[v] = edges[0].other_vert(v)
    height = (rim[v].co-v.co).dot(n)
    if abs(height) < PLANAR or height * distance <= 0 or abs(distance)+PLANAR < abs(height):
        return
    if any((b.co-a.co-height*n).length > PLANAR for a,b in rim.items()):
        return
    remaining = [f for f in session.faces if f not in walls]
    if len(remaining) < 4:
        return
    # Reconstruct the rim in isolation, then continue through ordinary
    # plane intersections. Keep source keys for attribute transfer.
    import bmesh
    bm = bmesh.new()
    try:
        verts = {v: bm.verts.new(v.co) for v in session.verts if v not in rim}
        src = {}
        for face in remaining:
            f = bm.faces.new([verts[rim.get(v, v)] for v in face.verts])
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


def extend(points, rings, supports, offset, target):
    points = list(map(Vector, points))
    loops = {k: list(ring) for k, ring in rings.items()}
    planes = {k: supports[k[0] if isinstance(k, tuple) else k] for k in loops}
    cap = loops[0]
    n = Vector(target.normal)
    moved = {}
    for i in cap:
        moved[i] = len(points)
        points.append(points[i] + offset * n)
    loops[0] = [moved[i] for i in cap]
    planes[0] = target
    for j, b in enumerate(cap):
        a = cap[j-1]
        # A neighboring panel traverses the common edge backwards.
        side = next((k for k, ring in loops.items()
                     if a in ring and ring[ring.index(a)-1] == b), None)
        if side is None:
            raise ValueError("Open shelf boundary")
        if abs(n.dot(Vector(planes[side].normal))) * abs(offset) < PLANAR * .25:
            ring = loops[side]
            pos = ring.index(a)
            ring[pos:pos] = [moved[b], moved[a]]
        else:
            key = (0, j+1)
            loops[key] = [a, b, moved[b], moved[a]]
            planes[key] = None
    keys = list(loops)
    polygons = list(loops.values())
    tree = BVHTree.FromPolygons(points, polygons)
    for i, j in tree.overlap(tree):
        if i != j and set(polygons[i]).isdisjoint(polygons[j]):
            raise ValueError("Shelf intersects another panel")
    return Replacement(points, loops, planes, set(keys))
