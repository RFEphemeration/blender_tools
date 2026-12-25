from .planes import Plane
from .intersections import closest_intersection


def plane(face):
    return Plane.through(face.normal, face.calc_center_median())


def fit(targets, vertices=None):
    """Solve every corner before writing any positions."""
    if vertices is None:
        vertices = {v for f in targets for v in f.verts}
    moves = {}
    for v in vertices:
        constraints = [targets[f] if f in targets else plane(f) for f in v.link_faces]
        moves[v] = closest_intersection(v.co, constraints)
    for v, co in moves.items():
        v.co = co
