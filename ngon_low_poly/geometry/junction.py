"""Continue a slide through a crowded junction without clipping the far branch."""
from mathutils import Vector
from .intersections import closest_intersection
from .limits import CONTACT, PLANAR
from .shelf import checked_shelf


def junctions(layout, supports, target):
    start = supports[0]
    direction = Vector(start.normal)
    distance = target.offset-start.offset
    cap = layout.faces[0]
    for v in cap.verts:
        if len(v.link_edges) != 3:
            continue
        rail = next(e for e in v.link_edges if e not in cap.edges)
        apex = rail.other_vert(v)
        depth = direction.dot(apex.co-v.co)
        if len(apex.link_edges) < 4 or not min(0, distance) < depth < max(0, distance):
            continue
        for side in rail.link_faces:
            other, = set(rail.link_faces)-{side}
            # At the apex, either expose the next face on this side or
            # reconnect a previously exposed strip to the stationary fan.
            edge, = [e for e in side.edges if apex in e.verts and e != rail]
            adjacent, = set(edge.link_faces)-{side}
            if adjacent == cap:
                continue
            neighbor, = [e.other_vert(v) for e in side.edges if v in e.verts and e != rail]
            undo = False
            if neighbor in cap.verts and len(neighbor.link_edges) == 3:
                panel, = set(neighbor.link_faces)-{cap, side}
                support = supports[layout.face_ids[panel]]
                if apex not in panel.verts and abs(Vector(support.normal).dot(apex.co)-support.offset) < PLANAR:
                    adjacent, undo = panel, True
            try:
                yield exchange(layout, supports, target, v, apex, side, other, adjacent,
                               neighbor if undo else None)
            except ValueError:
                continue


def exchange(layout, supports, target, v, apex, side, other, adjacent, undo):
    # Orient the side as apex -> v. The opposite direction is symmetric.
    a, b = layout.ids[apex], layout.ids[v]
    i, j, k = (layout.face_ids[f] for f in (side, other, adjacent))
    rings = layout.rings
    step = 1 if rings[i][rings[i].index(b)-1] == a else -1
    loops = {n: list(r[::step]) for n,r in rings.items()}
    pts = [Vector(p) for p in layout.points]
    drop = set()
    for corner in layout.faces[0].verts:
        if corner in (v, undo):
            continue
        idx = layout.ids[corner]
        if len(corner.link_edges) == 2:
            drop.add(idx)
            continue
        fixed = [supports[layout.face_ids[f]] for f in corner.link_faces if f != layout.faces[0]]
        pts[idx] = Vector(closest_intersection(corner.co, [target, *fixed]))
        for e in corner.link_edges:
            w = e.other_vert(corner)
            if len(w.link_edges) == 2 and (pts[idx]-w.co).dot(corner.co-w.co) < 0:
                drop.add(layout.ids[w])
    pts[b] = Vector(closest_intersection(v.co, (target, supports[j], supports[k])))
    if undo:
        c = layout.ids[undo]
        drop.add(c)
        loops[i].remove(b)
        loops[k][loops[k].index(c):loops[k].index(c)+1] = [a, b]
    else:
        c = len(pts)
        pts.append(Vector(closest_intersection(v.co, (target, supports[i], supports[k]))))
        loops[i].remove(a)
        loops[i][loops[i].index(b)] = c
        loops[0].insert(loops[0].index(b), c)
        pos = loops[k].index(a)+1
        loops[k][pos:pos] = [b,c]
    for idx in drop - ({c} if undo else set()):
        point = list(layout.ids)[idx]
        x, y = [e.other_vert(point).co-point.co for e in point.link_edges]
        if x.dot(y) >= 0 or x.cross(y).length > CONTACT * (x-y).length:
            raise ValueError("Bent rail")
    ids = {old:new for new,old in enumerate(x for x in range(len(pts)) if x not in drop)}
    loops = {n:[ids[x] for x in r[::step] if x in ids] for n,r in loops.items()}
    if any(len(r)<3 for r in loops.values()):
        raise ValueError("Collapsed junction")
    planes = dict(enumerate(supports))
    planes[0] = target
    return checked_shelf([pts[x] for x in ids], loops, planes)
