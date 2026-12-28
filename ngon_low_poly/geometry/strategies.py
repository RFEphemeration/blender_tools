"""Fallback order per edit. Only retry geometry rejections, never programming errors."""
from itertools import combinations, islice
from mathutils import Vector
from .contacts import short_neighbors
from .constraints import local_face_moves, partial_rim, rim_moves, warped
from .patch import CornerFanError
from .limits import NarrowPanel
from .merge_split import rim_positions
from .topology import activate_face, merge_region


FACE_RESOLUTIONS = (
    ('AUTO', "Automatic", "Try plane intersections first, then local repairs and fallbacks"),
    ('FIXED', "Fixed Planes", "Extend or trim surrounding planes, allowing corner splits and collapses"),
    ('FLEX', "Flexible Triangles", "Slide rim vertices on fixed n-gons and let triangles hinge without adding faces"),
    ('FIT', "Fit Neighbors", "Adjust nearby vertices together to fit the new plane and keep panels planar"),
    ('PROJECT', "Project and Split", "Project the rim onto the target plane and split bent neighbors locally"),
)


def fit_neighbors(session, target):
    active = session.faces[0]
    normal = Vector(target.normal)
    fitted, _ = rim_positions(session.bm, active, target)
    travel = max(abs(normal.dot(v.co)-target.offset) for v in active.verts)
    budget = min(session.limit, 2 * travel)
    if any((p-v.co).length > budget for v,p in fitted.items()):
        raise ValueError("Neighbor fit exceeds local travel")
    moves = {v: p for v, p in fitted.items() if v.co != p}
    if not moves:
        raise ValueError("No valid neighbor movement")
    session.method = 'Fit neighbors'
    return session.stage(session.patch.propose(moves, fitted_cap=target))


def project_rim(session, target):
    normal = Vector(target.normal)
    moves = {v: v.co + normal*(target.offset-normal.dot(v.co)) for v in session.faces[0].verts}
    if any((point-v.co).length > session.limit for v, point in moves.items()):
        raise ValueError("Projection exceeds local travel")
    return moves


def explicit_fit(session, target):
    if Vector(target.normal).dot(session.faces[0].normal) <= 0:
        raise ValueError("Would reverse the face")
    if session.resolution == 'FIT':
        return fit_neighbors(session, target)
    if session.resolution == 'FLEX':
        return bridge_fit(session, target, require_mixed=False)
    if session.resolution == 'PROJECT':
        session.method = 'Project and split'
        return session.flex_patch(project_rim(session, target))
    raise ValueError("Unknown face resolution")


def bridge_fit(session, target, *, require_mixed=True):
    """Keep all intact n-gon supports and let triangular bridges articulate."""
    face = session.faces[0]
    near = {g for v in face.verts for g in v.link_faces if g != face}
    if session.warped or (require_mixed and (
            not any(len(g.verts)==3 for g in near) or not any(len(g.verts)>3 for g in near))):
        raise ValueError("No mixed bridge")
    moves = local_face_moves(face, target, (), session.limit)
    proposal = session.patch.propose(moves, fitted_cap=target)
    if len(proposal.loops) != len(session.faces):
        raise ValueError("Would split a supporting panel")
    from .shelf import checked_shelf
    checked_shelf(proposal.points, proposal.loops, proposal.supports)
    session.method = 'Flexible triangles'
    return session.stage(proposal)


def solve_face(session, target, distance, *, failure=None):
    if session.resolution not in {'AUTO', 'FIXED'}:
        return explicit_fit(session, target)
    try:
        if failure is not None:
            raise failure
        if distance is not None:
            return session.rebuild_translation(target, distance)
        return session.rebuild_rotation(target)
    except ValueError as exc:
        active = session.faces[0]
        twisted = active in session.warped or bool(session.soft)
        if session.resolution == 'FIXED' and twisted:
            try:
                moves = rim_moves({active: target}, session.soft, limit=session.limit)
                result = session.stage(session.patch.propose(moves, fitted_cap=target, soft=session.soft))
                session.method = 'Weighted neighbors'
                return result
            except ValueError:
                pass  # A real contact may still need a corner split.
        # A previous rotation can leave a fully planar but still
        # ambiguous fan of triangles around the same selected corner.
        crowded = any(len(v.link_faces) > 3 for v in active.verts)
        # A fixed-support solution can leave a tiny shelf. For rotations
        # also try moving just the rim and repartitioning its neighbors.
        narrow = distance is None and (isinstance(exc, NarrowPanel) or
                                       (getattr(session, "minimum", 0) and not session.solid
                                        and any(e.is_manifold and not e.is_convex for e in active.edges)))
        if session.resolution == 'AUTO' and not crowded and distance is None and not session.solid:
            try:
                return bridge_fit(session, target)
            except ValueError:
                pass
        if not narrow and (session.solid or not (twisted or crowded or isinstance(exc, CornerFanError))):
            raise
        if failure is None and crowded and not session.warped and not session.solid:
            try:
                return session.trim_neighbors(target)
            except ValueError:
                pass
        corners = [v for v in active.verts if len(v.link_faces) == 4
                   and all(e.is_manifold for e in v.link_edges)]
        # A reversed panel at either end can invalidate both single flips.
        # Bound the extra attempts on large n-gons during drag.
        for size in range(1, min(1 if session.warped or distance is not None else 3, len(corners)) + 1):
            for subset in islice(combinations(corners, size), None if size == 1 else 8):
                try:
                    session.method = 'Alternate split'
                    return session.rebuild_rotation(target, alternate=subset)
                except ValueError:
                    continue
        if session.resolution == 'FIXED':
            raise
        if crowded and distance is None:
            try:
                return bridge_fit(session, target)
            except ValueError:
                pass
        normal = Vector(target.normal)
        if normal.dot(active.normal) <= 0:
            raise
        try:
            moves = local_face_moves(active, target, session.warped, session.limit)
            session.method = 'Fit rim'
            return session.flex_patch(moves)
        except ValueError:
            # At crowded corners a stationary outer rim can invert a small
            # triangle. Fit the adjoining panels before cutting diagonals.
            if crowded and not session.warped and not session.solid:
                try:
                    return fit_neighbors(session, target)
                except ValueError:
                    pass
            # Keep all other panel supports when only one or two of them
            # prevent a fit. Prefer a short rim movement within each tier.
            panels = sorted({f for v in active.verts for f in v.link_faces
                             if f != active and len(f.verts) > 3 and f not in session.warped},
                            key=lambda f: f.index)
            if not session.warped and distance is None and len(panels) <= 10:
                for size in (1, 2):
                    candidates = []
                    for omit in combinations(panels, size):
                        try:
                            trial = local_face_moves(active, target, set(session.warped).union(omit), session.limit)
                        except ValueError:
                            continue
                        candidates.append(trial)
                    for trial in sorted(candidates, key=lambda m: sum((v.co-p).length_squared for v,p in m.items()))[:4]:
                        try:
                            session.method = 'Release planes'
                            return session.flex_patch(trial)
                        except ValueError:
                            continue
            for factor in (() if session.warped or distance is not None else (4, 2, 1.25)):
                try:
                    trial = partial_rim(active, target, session.warped, factor)
                    if all((point-v.co).length <= session.limit for v, point in trial.items()):
                        session.method = 'Partial rim'
                        return session.flex_patch(trial)
                except ValueError:
                    continue
            # Near-parallel supporting planes can send the corner far
            # beyond the next edge. Split only the newly bent panels
            # instead of insisting that those supports stay fixed.
            session.method = 'Project and split'
            moves = project_rim(session, target)
            try:
                return session.flex_patch(moves)
            except ValueError:
                collapse = short_neighbors(active, moves, session.limit)
                if not collapse:
                    raise
                session.method = 'Project and collapse'
                return session.flex_patch(moves, collapse)


def clean_merge_rim(bm, face, candidates):
    """Remove a former seam endpoint only when both panels share a straight rail."""
    from .limits import CONTACT
    import bmesh
    # Don't discard per-corner data, weights or authored edge attributes.
    for seq in (bm.verts, bm.edges, bm.loops):
        for name in ('float','int','bool','string','float_vector','color','float_color',
                     'uv','deform','shape','skin','crease','bevel_weight'):
            layers = getattr(seq.layers, name, None)
            if layers and any(not layer.name.startswith(('.select_', '.hide_')) for layer in layers.values()):
                return face
    for v in candidates:
        if (not v.is_valid or v not in face.verts or v.hide or v in bm.select_history
                or len(v.link_edges) != 2 or len(v.link_faces) != 2):
            continue
        if any(e.hide or e.seam or not e.smooth or not e.is_contiguous for e in v.link_edges):
            continue
        if any(g.hide or len(g.verts) <= 3 for g in v.link_faces):
            continue
        a,b = [e.other_vert(v) for e in v.link_edges]
        if a.hide or b.hide or bm.edges.get((a,b)):
            continue
        x,y = a.co-v.co, b.co-v.co
        if x.dot(y) >= 0 or x.cross(y).length > CONTACT*(x-y).length:
            continue
        remaining = set(face.verts)-{v}
        bmesh.ops.dissolve_verts(bm, verts=[v], use_face_split=False)
        face = next((g for g in a.link_faces if set(g.verts)==remaining), None)
        if face is None:
            raise ValueError("Dissolve lost the merged boundary")
    return face


def merge_selection(bm, indices, active, average, strict, adaptive, report=None):
    from .topology import index_mesh
    choices = (False, True) if average is None and active in indices else (average is not False,)
    candidates = []
    failures = {}
    for mode in choices:
        try:
            candidates.append(merge_trial(bm, indices, active, mode, strict, adaptive))
        except ValueError as exc:
            label = "Average" if mode else f"Active face {active}"
            failures[mode] = f"{label}: {exc}"
    if not candidates:
        raise ValueError(" | ".join(failures.values()))
    if report and average is None:
        if active not in indices:
            report("Using Average because no selected face is active")
        elif failures:
            winner = "Average" if False in failures else "Active Face"
            report(f"Using {winner}. {next(iter(failures.values()))}")
    # Stable minimum keeps the active plane on ties. Replay just the
    # winning validated strategy, without repeating its fallback search.
    _, apply = min(candidates, key=lambda item: item[0])
    apply(bm)
    index_mesh(bm)


def merge_trial(bm, indices, active, average, strict, adaptive):
    from .topology import validate_edit

    failures = {}

    def attempt(strategy="fixed", warped_ok=False):
        def apply(mesh):
            edit(mesh, strategy)
        try:
            return validate_edit(bm, apply, allow_existing_warp=warped_ok), apply
        except ValueError as exc:
            failures[strategy] = str(exc)
            raise ValueError(f"{strategy}: {exc}") from exc

    def rejected():
        return ValueError(" | ".join(f"{method}: {reason}" for method, reason in failures.items()))

    def edit(mesh, strategy="fixed"):
        region = [mesh.faces[i] for i in indices]
        positions = {v: v.co.copy() for f in region for v in f.verts}
        span = max(e.calc_length() for f in region for e in f.edges)
        seams = {v for f in region for e in f.edges if len(e.link_faces) == 2
                 and all(g in region for g in e.link_faces) for v in e.verts}
        face = merge_region(mesh, indices, active, average, strict, strategy=strategy)
        if any(v.is_valid and (v.co-p).length > 2*span for v,p in positions.items()):
            raise ValueError("Merge exceeds local corner travel")
        face = clean_merge_rim(mesh, face, sorted((v for v in seams if v.is_valid), key=lambda v:v.index))
        activate_face(mesh, face)

    try:
        return attempt()
    except ValueError:
        if strict:
            raise
    region = {bm.faces[i] for i in indices}
    neighbors = {g for f in region for v in f.verts for g in v.link_faces} - region
    twisted = any(warped(f) for f in neighbors)
    if not twisted or len(indices) == 2 or not adaptive:
        methods = ("translate", "relax", "partial", "hinge") if twisted else ("translate", "relax", "hinge")
        if twisted or any(len(g.verts) == 3 for g in neighbors):
            methods = ("bridge", *methods)
        if len(indices) == 2:
            methods += ("common",)
        for method in methods:
            try:
                return attempt(method, twisted)
            except ValueError:
                continue
        if not adaptive:
            raise rejected() from None
    if adaptive and len(indices) == 2:
        try:
            return attempt("collapse", True)
        except ValueError:
            pass
    if twisted:
        try:
            return attempt("warped", True)
        except ValueError:
            pass
    try:
        return attempt("split", twisted)
    except ValueError:
        raise rejected() from None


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
