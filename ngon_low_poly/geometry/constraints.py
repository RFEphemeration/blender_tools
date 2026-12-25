from math import dist
from .planes import Plane
from .intersections import closest_intersection


def plane(face):
    return Plane.through(face.normal, face.calc_center_median())


def rotation_limit(face):
    return 10 * max(e.calc_length() for e in face.edges)


def warped(face):
    if len(face.verts) <= 3:
        return False
    origin = face.verts[0].co
    return any(abs(face.normal.dot(v.co - origin)) > 1e-5 for v in face.verts)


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
