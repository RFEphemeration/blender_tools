from .limits import PLANAR, rotation_limit
from math import dist, hypot
from .planes import Plane, cross, scale
from .intersections import closest_intersection


def average_normal(faces):
    """Weight each original unit normal by its object-space surface area."""
    from mathutils import Vector
    x = y = z = total = 0.0
    for face in faces:
        area = face.calc_area()
        nx, ny, nz = face.normal
        x += area * nx
        y += area * ny
        z += area * nz
        total += area
    length = hypot(x, y, z)
    if length <= 1e-6 * total:
        raise ValueError("Selected normals cancel out. Choose Active Face")
    return Vector((x / length, y / length, z / length))


def plane(face):
    if len(face.verts) == 3:
        # BMesh stores both normals and centers in single precision.
        # Reconstruct from the shared coordinates in double precision so
        # shallow neighboring triangles intersect at their common vertex.
        a, b, c = (tuple(v.co) for v in face.verts)
        n = cross(tuple(x-y for x,y in zip(b,a)), tuple(x-y for x,y in zip(c,a)))
        length = hypot(*n)
        if length:
            return Plane.through(scale(n, 1/length), a)
    return Plane.through(face.normal, face.calc_center_median())


def local_face_moves(face, target, twisted, limit=None):
    """Fit the moving rim without treating warped neighbors as exact planes."""
    from mathutils import Vector
    if face.normal.dot(Vector(target.normal)) <= 0:
        raise ValueError("Rotation would reverse the face")
    supports = {f: plane(f) for v in face.verts for f in v.link_faces
                if f != face and f not in twisted and len(f.verts) > 3}
    moves = {}
    for v in face.verts:
        fixed = [supports[f] for f in v.link_faces if f in supports]
        point = Vector(closest_intersection(v.co, [target, *fixed]))
        if limit is not None and (point-v.co).length > limit:
            raise ValueError("Rotation exceeds the corner travel limit")
        moves[v] = point
    return moves


def partial_rim(face, target, warped_faces, factor):
    """Retain feasible supports independently at each corner of a large rim."""
    from itertools import combinations
    from mathutils import Vector
    moves = {}
    for v in face.verts:
        projection = Vector(closest_intersection(v.co, [target]))
        radius = factor * (projection-v.co).length + PLANAR
        fixed = [plane(f) for f in v.link_faces
                 if f != face and f not in warped_faces and len(f.verts) > 3]
        moves[v] = projection
        for count in (2, 1):
            options = []
            for subset in combinations(fixed, count):
                try:
                    point = Vector(closest_intersection(v.co, [target, *subset]))
                except ValueError:
                    continue
                if (point-v.co).length <= radius:
                    options.append(point)
            if options:
                moves[v] = min(options, key=lambda p: (p-v.co).length_squared)
                break
    return moves


def warped(face):
    if len(face.verts) <= 3:
        return False
    origin = face.verts[0].co
    n = face.normal
    return any(abs(n.dot(v.co - origin)) > PLANAR for v in face.verts)


def affected_vertices(vertices):
    """Include twisted polygons reached by this edit, stopping at planar ones."""
    result = set(vertices)
    pending = list(result)
    seen = set()
    while pending:
        for face in pending.pop().link_faces:
            if face in seen:
                continue
            seen.add(face)
            if warped(face):
                for v in face.verts:
                    if v not in result:
                        result.add(v)
                        pending.append(v)
    return result


def fit(targets, vertices=None, max_travel=None):
    """Solve every corner before writing any positions."""
    if vertices is None:
        vertices = affected_vertices(v for f in targets for v in f.verts)
    moves = {}
    for v in vertices:
        constraints = [targets[f] if f in targets else plane(f) for f in v.link_faces]
        moves[v] = closest_intersection(v.co, constraints)
        if max_travel is not None and dist(v.co, moves[v]) > max_travel:
            raise ValueError("Rotation exceeds the corner travel limit")
    for v, co in moves.items():
        v.co = co
