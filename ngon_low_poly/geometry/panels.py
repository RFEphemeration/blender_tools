"""Partition a bent polygon without exposing every tessellation edge."""
import bmesh
from .limits import PLANAR
from mathutils.geometry import normal


def tessellate(bm, faces):
    """Group Blender's loop triangles by source panel at the current positions."""
    triangles = {face: [] for face in faces}
    for tri in bm.calc_loop_triangles():
        face = tri[0].face
        if face in triangles:
            triangles[face].append([loop.vert for loop in tri])
    return triangles


def check_triangle(triangle, original, co):
    """Compare a source triangle with the same three corners after the edit."""
    a, b, c = (co[v] for v in triangle)
    x, y, z = (original[v] if original is not None else v.co for v in triangle)
    if (b-a).cross(c-a).dot((y-x).cross(z-x)) <= 0:
        raise ValueError("Triangle flipped")


def checked_tessellation(face, triangles, original, co):
    """An uncut convex quad has two valid source tessellations."""
    try:
        for tri in triangles:
            check_triangle(tri, original, co)
        return triangles
    except ValueError:
        if len(face.verts) != 4 or not flat(list(face.verts), original):
            raise
        a, b, c, d = face.verts
        # Use the other diagonal only if it was interior before the move.
        if a in triangles[0] and c in triangles[0]:
            a, b, c, d = b, c, d, a
        alternative = [[a, b, c], [c, d, a]]
        axis = normal([original[v] for v in face.verts])
        for tri in alternative:
            x, y, z = (original[v] for v in tri)
            if (y-x).cross(z-x).dot(axis) <= 0:
                raise
            check_triangle(tri, original, co)
        return alternative


def flat(ring, co):
    if len(ring) == 3:
        return True
    n = normal([co[v] for v in ring])
    return n.length_squared > 0 and all(abs(n.dot(co[v]-co[ring[0]])) <= PLANAR for v in ring)


def join(a, b):
    """Splice two oriented boundaries around their shared diagonal."""
    shared = set(a).intersection(b)
    if len(shared) != 2:
        return None
    for i, v in enumerate(a):
        if v in shared and a[i-1] in shared:
            j = b.index(a[i-1])
            if b[j-1] == v:
                return (a[i:] + a[:i]) + (b[j:] + b[:j])[1:-1]
    return None


def partition(ring, triangles, co, moving, *, keep_stationary=False, original=None):
    if flat(ring, co):
        return [ring]
    # For a convex panel, isolate the displaced corner(s) with a single
    # chord if possible. A fan from Blender may instead touch every vertex.
    starts = [i for i, v in enumerate(ring) if v in moving and ring[i-1] not in moving]
    if len(starts) == 1:
        ordered = ring[starts[0]:] + ring[:starts[0]]
        split = next(i for i, v in enumerate(ordered) if v not in moving)
        rest = ordered[split:]
        if len(rest) >= 3:
            strip = [ordered[-1], *ordered[:split+1]]
            old = [original[v] if original else v.co for v in ordered]
            axis = normal(old)
            convex = all((p-old[i-1]).cross(old[(i+1)%len(old)]-p).dot(axis) > 0
                         for i, p in enumerate(old))
            # A convex ear is also safe on a concave polygon when no
            # other projected vertex lies in the clipped triangle.
            if split == 1 and not convex:
                a, b, c = old[-1], old[0], old[1]
                convex = (b-a).cross(c-b).dot(axis) > 0 and not any(
                    all((y-x).cross(p-x).dot(axis) >= -1e-8 for x,y in ((a,b),(b,c),(c,a)))
                    for p in old[2:-1])
            if (convex and flat(rest, co) and flat(strip, co)
                    and normal([co[v] for v in strip]).dot(axis) > 0):
                return [strip, rest]

    # On a concave panel only remove diagonals from the existing tessellation.
    return rejoin(triangles, co, moving, keep_stationary)


def rejoin(triangles, co, moving=(), keep_stationary=False):
    """Remove internal diagonals only among fragments of one original polygon."""
    pieces = []
    for tri in triangles:
        part = list(tri)
        while True:
            for i, other in enumerate(pieces):
                combined = join(part, other)
                if combined and ((keep_stationary and moving.isdisjoint(combined))
                                 or flat(combined, co)):
                    part = combined
                    pieces.pop(i)
                    break
            else:
                break
        pieces.append(part)
    return pieces


def split_panel(bm, face, parts):
    """Insert retained diagonals on the original face, preserving boundary data."""
    panels = [face]
    for part in parts:
        for a, b in zip(part, part[1:] + part[:1]):
            edge = bm.edges.get((a, b))
            if edge and any(f in panels for f in edge.link_faces):
                continue
            panel = next((p for p in panels if a in p.verts and b in p.verts), None)
            if edge or panel is None:
                raise ValueError("Cannot insert a diagonal across another panel")
            new, _ = bmesh.utils.face_split(panel, a, b)
            if new is None:
                raise ValueError("Cannot split bent panel")
            panels.append(new)
    return panels


def split_bent_panels(bm, triangles, moving, original, *, keep_warped=()):
    """Apply a local partition, keeping the active face on the moved corner."""
    co = {v: v.co for v in original}
    for face, tris in triangles.items():
        if moving.isdisjoint(face.verts):
            continue
        parts = partition(list(face.verts), tris, co, moving, original=original,
                          keep_stationary=face in keep_warped)
        if len(parts) <= 1:
            continue
        active = face == bm.faces.active
        pieces = split_panel(bm, face, parts)
        if active:
            bm.faces.active = max(pieces, key=lambda f: len(moving.intersection(f.verts)))
