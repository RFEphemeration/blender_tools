from .limits import MIN_AREA, PLANAR, rotation_limit
from math import dist, hypot, fsum
from typing import NamedTuple
from .planes import Plane, cross, scale, dot
from .intersections import closest_intersection


class PanelFit(NamedTuple):
    """Oriented area, centroid plane and maximum departure in object space."""
    plane: Plane
    area: float
    deviation: float
    confidence: float


def panel_fit(points):
    """Sum signed area vectors. Internal triangulation edges cancel in pairs."""
    points = [tuple(p) for p in points]
    center = tuple(fsum(axis)/len(points) for axis in zip(*points))
    local = [tuple(x-c for x,c in zip(p,center)) for p in points]
    pieces = [cross(local[i-1], p) for i,p in enumerate(local)]
    area_vector = tuple(fsum(axis) for axis in zip(*pieces))
    length = hypot(*area_vector)
    if length <= max(2*MIN_AREA, 1e-6*fsum(hypot(*p) for p in pieces)):
        raise ValueError("Face has no stable average normal (collapsed or opposing areas)")
    support = Plane.through(scale(area_vector, 1/length), center)
    deviation = max(abs(dot(support.normal,p)) for p in local)
    radius = max(hypot(*p) for p in local)
    # A maximum departure of 1% of the radius halves the plane preference.
    confidence = 1 / (1 + (deviation / (.01*radius))**2)
    return PanelFit(support, length*.5, deviation, confidence)


def warped_supports(faces):
    return {f: panel_fit(v.co for v in f.verts) for f in faces if warped(f)}


def check_warp(soft, moves):
    """Only an existing, intact warped loop can retain its prior deviation."""
    for face, old in soft.items():
        new = panel_fit(moves.get(v, v.co) for v in face.verts)
        if new.deviation > old.deviation + PLANAR:
            raise ValueError(f"Face {face.index} would become more warped")


def rim_moves(targets, soft, *, seeds=None, limit=None, omitted=()):
    """Exact selected and planar n-gon constraints, soft warped supports.

    Project the seed into the hard intersection, then minimize displacement
    and weighted plane residuals inside that intersection. Triangles can hinge.
    """
    from mathutils import Matrix, Vector
    moves = {}
    neighbors = {f for panel in targets for v in panel.verts for f in v.link_faces}
    supports = {f:plane(f) for f in neighbors if f not in targets and f not in soft
                and f not in omitted and len(f.verts) > 3}
    for v in {v for f in targets for v in f.verts}:
        fixed = [targets[f] for f in v.link_faces if f in targets]
        fixed.extend(supports[f] for f in v.link_faces if f in supports)
        seed = seeds[v] if seeds is not None else v.co
        try:
            point = Vector(closest_intersection(seed, fixed))
        except ValueError as exc:
            raise ValueError(f"vertex {v.index}, {len(fixed)} fixed planes: {exc}") from exc
        preferences = [soft[f] for f in v.link_faces if f in soft and f not in targets]
        if preferences:
            # A small positive displacement penalty also bounds a fit to
            # near-parallel supports. Never intersect those as hard planes.
            axes = [(p.normal, 0.) for p in fixed]
            system = Matrix.Identity(3)
            rhs = Vector()
            for fit in preferences:
                n, d = fit.plane
                tangent = Vector(closest_intersection(n, axes))
                weight = 16 * fit.confidence
                rhs += tangent * (weight * (d - dot(n, point)))
                for i in range(3):
                    system[i] += tangent * (weight*tangent[i])
            point += system.inverted() @ rhs
            point = Vector(closest_intersection(point, fixed))
        if limit is not None and (point-v.co).length > limit:
            raise ValueError("Fit exceeds the corner travel limit")
        moves[v] = point
    return moves


def average_normal(faces):
    """Weight each original unit normal by its object-space surface area."""
    from mathutils import Vector
    x = y = z = total = 0.0
    for face in faces:
        if warped(face):
            fit = panel_fit(v.co for v in face.verts)
            area = fit.area
            nx, ny, nz = fit.plane.normal
        else:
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
    elif warped(face):
        return panel_fit(v.co for v in face.verts).plane
    return Plane.through(face.normal, face.calc_center_median())


def local_face_moves(face, target, twisted, limit=None):
    """Fit the moving rim without treating warped neighbors as exact planes."""
    from mathutils import Vector
    if face.normal.dot(Vector(target.normal)) <= 0:
        raise ValueError("Rotation would reverse the face")
    return rim_moves({face: target}, warped_supports(twisted), limit=limit, omitted=twisted)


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
