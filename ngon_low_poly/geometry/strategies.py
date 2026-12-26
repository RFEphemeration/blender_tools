"""Fallback order per edit. Only retry geometry rejections, never programming errors."""
from mathutils import Vector
from .contacts import short_neighbors
from .constraints import local_face_moves, warped
from .patch import CornerFanError
from .limits import NarrowPanel
from .topology import activate_face, commit, merge_region


def solve_face(session, target, distance):
    try:
        if distance is not None:
            return session.rebuild_translation(target, distance)
        return session.rebuild_rotation(target)
    except ValueError as exc:
        active = session.faces[0]
        # A previous rotation can leave a fully planar but still
        # ambiguous fan of triangles around the same selected corner.
        twisted = any(f in session.warped for v in active.verts for f in v.link_faces)
        crowded = any(len(v.link_faces) > 3 for v in active.verts)
        # A fixed-support solution can leave a tiny shelf. For rotations
        # also try moving just the rim and repartitioning its neighbors.
        narrow = distance is None and (isinstance(exc, NarrowPanel) or
                                       (getattr(session, "minimum", 0) and not session.solid
                                        and any(e.is_manifold and not e.is_convex for e in active.edges)))
        if not narrow and (session.solid or not (twisted or crowded or isinstance(exc, CornerFanError))):
            raise
        for vertex in active.verts:
            if len(vertex.link_faces) == 4 and all(e.is_manifold for e in vertex.link_edges):
                try:
                    return session.rebuild_rotation(target, alternate=vertex)
                except ValueError:
                    continue
        normal = Vector(target.normal)
        if normal.dot(active.normal) <= 0:
            raise
        try:
            moves = local_face_moves(active, target, session.warped, session.limit)
            return session.flex_patch(moves)
        except ValueError:
            # Near-parallel supporting planes can send the corner far
            # beyond the next edge. Split only the newly bent panels
            # instead of insisting that those supports stay fixed.
            moves = {v: v.co + normal*(target.offset-normal.dot(v.co)) for v in active.verts}
            if any((point-v.co).length > session.limit for v, point in moves.items()):
                raise
            try:
                return session.flex_patch(moves)
            except ValueError:
                collapse = short_neighbors(active, moves, session.limit)
                if not collapse:
                    raise
                return session.flex_patch(moves, collapse)


def merge_selection(bm, indices, active, average, strict, adaptive):
    def edit(mesh, strategy="fixed"):
        face = merge_region(mesh, indices, active, average, strict, strategy=strategy)
        activate_face(mesh, face)

    try:
        return commit(bm, edit)
    except ValueError:
        if strict:
            raise
    region = {bm.faces[i] for i in indices}
    neighbors = {g for f in region for v in f.verts for g in v.link_faces} - region
    twisted = any(warped(f) for f in neighbors)
    if not twisted or not adaptive:
        try:
            return commit(bm, lambda m: edit(m, "relax"))
        except ValueError:
            if not adaptive:
                raise ValueError("Cannot merge without changing neighboring topology") from None
    if twisted:
        return commit(bm, lambda m: edit(m, "warped"), allow_existing_warp=True)
    commit(bm, lambda m: edit(m, "split"))


def solve_edge_move(drag):
    if not drag.session.closed:
        moves = drag.direct_moves()
        if moves:
            return drag.session.flex_patch(moves)
    try:
        targets = drag.targets()
    except ValueError:
        if drag.parallel or drag.direction == 'D':
            raise
        return drag.session.flex_patch(drag.endpoint_moves())
    if not drag.parallel and drag.direction != 'D':
        # A hinge can pass through flat and turn a ridge into a valley.
        # Intersecting its two half-spaces can cut away the outer panels
        # instead. Prefer a validated local fold on the requested edge.
        a, b = drag.edge.link_faces
        before = a.normal.cross(b.normal)
        after = Vector(targets[a].normal).cross(Vector(targets[b].normal))
        if before.dot(after) < 0:
            return drag.session.flex_patch(drag.endpoint_moves())
    try:
        result = drag.session.transform(targets, drag.limit)
    except ValueError:
        if drag.parallel:
            raise
        return drag.session.flex_patch(drag.endpoint_moves())
    if drag.parallel or drag.direction == 'D':
        return result
    # Keep clean plane intersections when they hit the requested edge
    # or remove a panel. Otherwise split locally to follow the mouse.
    verts, faces = result
    endpoints = set(faces[0].verts).intersection(faces[drag.session.second_index].verts)
    moves = drag.endpoint_moves()
    if len(faces) < len(drag.session.faces) or all(
            min((v.co-p).length for v in endpoints) < 1e-5 for p in moves.values()):
        return result
    try:
        direct = drag.session.flex_patch(moves)
    except ValueError:
        return result
    drag.session.delete(verts)
    return direct
