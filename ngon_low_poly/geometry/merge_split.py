"""Keep bent panels around a merged rim from folding through themselves."""
import bmesh
from mathutils import Vector
from .constraints import plane, warped
from .intersections import closest_intersection
from .panels import partition


def fit_merge_boundary(bm, face, target):
    rim = set(face.verts)
    neighbors = {f for v in rim for f in v.link_faces if f != face}
    bent = {f for f in neighbors if warped(f)}
    fixed = {f: plane(f) for f in neighbors if len(f.verts) > 3 and f not in bent}
    constraints = {v: [target, *(fixed[f] for f in v.link_faces if f in fixed)] for v in rim}
    positions = {v: Vector(closest_intersection(v.co, planes)) for v, planes in constraints.items()}
    # A rim can move past a corner of the neighboring panel. Let that
    # corner slide too, subject to the other panels that meet it.
    for v in {v for f in bent for v in f.verts} - rim:
        constraints[v] = [plane(f) for f in v.link_faces if f not in bent and len(f.verts)>3]
        positions[v] = v.co.copy()
    panels = {f: [] for f in bent}
    original = {v: v.co.copy() for f in panels for v in f.verts}
    # Use the original tessellation. Re-tessellating after the edit can
    # conceal a reversal by choosing the other diagonal.
    triangles = []
    for tri in bm.calc_loop_triangles():
        vs = tuple(loop.vert for loop in tri)
        if tri[0].face in panels:
            panels[tri[0].face].append(vs)
        elif len(tri[0].face.verts) != 3 or tri[0].face == face:
            continue
        if not any(v in positions for v in vs):
            continue
        a,b,c = (v.co for v in vs)
        n = (b-a).cross(c-a)
        triangles.append((vs, n.normalized(), n.length))
    # Signed double area is linear in one corner. Move the least distance
    # along the allowed intersection to leave a small positive margin.
    for _ in range(80):
        changed = False
        for tri, normal, area in triangles:
            points = [positions.get(v, v.co) for v in tri]
            a,b,c = points
            deficit = .05 * area - normal.dot((b-a).cross(c-a))
            if deficit <= 1e-5 * area:
                continue
            options = []
            for i,v in enumerate(tri):
                if v not in positions:
                    continue
                gradient = (points[(i+1)%3]-points[i-1]).cross(normal)
                step = Vector(closest_intersection(gradient, [(p.normal, 0) for p in constraints[v]]))
                gain = gradient.dot(step)
                if gain > 1e-10:
                    options.append((gain, v, step))
            if not options:
                raise ValueError("No room to split a folded neighbor")
            total = sum(item[0] for item in options)
            for gain, v, step in options:
                positions[v] += step * (deficit * 1.05 / total)
            changed = True
        if not changed:
            break
    else:
        raise ValueError("Merge would fold a neighboring polygon")

    moved = {v for v in positions if (positions[v]-v.co).length > 1e-6}
    for v, co in positions.items():
        v.co = co
    co = {v: v.co for v in original}
    for f, parts in panels.items():
        if moved.isdisjoint(f.verts):
            continue
        f.normal_update()
        if not warped(f):
            continue
        pieces = [f]
        for tri in partition(list(f.verts), parts, co, moved, original=original):
            for a,b in zip(tri, tri[1:]+tri[:1]):
                if bm.edges.get((a,b)) is None:
                    panel = next((p for p in pieces if a in p.verts and b in p.verts), None)
                    if panel is None:
                        raise ValueError("Cannot split neighboring polygon")
                    new, _ = bmesh.utils.face_split(panel, a, b)
                    pieces.append(new)
