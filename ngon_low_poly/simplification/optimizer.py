from .normal_clustering import clusters, direction_count
from .candidates import candidates, shortlist, apply_batch
from .reduction import reduce_vertices
from mathutils.kdtree import KDTree
from ..geometry.topology import index_mesh, validate
from ..geometry.constraints import warped
import bmesh


def split_twisted(mesh):
    faces = [f for f in mesh.faces if warped(f)]
    bmesh.ops.triangulate(mesh, faces=faces)


def plan(bm, goals):
    """Search on copies so an interrupted search leaves the original intact."""
    current = bm.copy()
    edits = 0
    try:
        index_mesh(current)
        original = (len(current.verts), len(current.faces), len(clusters(current.faces, goals.angle)))
        prepare = any(warped(f) for f in current.faces)
        if prepare:
            split_twisted(current)
            index_mesh(current)
        validate(current, {})
        scale = max(e.calc_length() for e in current.edges)
        closed = all(e.is_manifold for e in current.edges)
        budget = min(goals.steps, len(current.verts)-goals.vertices)
        if goals.batch_size > 1 and budget >= 16:
            # Judge the complete sequence together. Intermediate collapses
            # may temporarily increase the number of distinct directions.
            v, f, n = original
            best = goals.cost(v, n, f)
            winner = None
            for strips in (True, False):
                trial = current.copy()
                try:
                    index_mesh(trial)
                    points = list(trial.verts)
                    positions = [v.co.copy() for v in points]
                    accepted = reduce_vertices(trial, budget, goals.batch_size, strips)
                    if not accepted or (closed and any(e.is_boundary for e in trial.edges)):
                        continue
                    error = displacement(trial, points, positions) / (len(points)*scale**2)
                    score = goals.cost(len(trial.verts), direction_count(trial.faces, goals.angle),
                                       len(trial.faces)) + goals.preservation*error
                    if score < best:
                        if winner is not None:
                            winner.free()
                        winner, trial, best, edits = trial, None, score, accepted
                except (ValueError, RuntimeError):
                    continue
                finally:
                    if trial is not None:
                        trial.free()
            if winner is not None:
                current.free()
                current = winner
        while edits < goals.steps:
            groups = clusters(current.faces, goals.angle)
            count = len(current.verts)
            best = goals.cost(count, len(groups), len(current.faces))
            if not best:
                break
            winner = None
            characteristic = count - len(current.edges) + len(current.faces)
            positions = [v.co.copy() for v in current.verts]
            normals = [f.normal.copy() for f in current.faces]
            pool = list(candidates(current, groups, count > goals.vertices,
                                   len(groups) > goals.directions,
                                   0 < goals.faces < len(current.faces), goals.merge_angle))
            remaining = min(goals.batch_size, goals.steps - edits)
            excess = len(groups) - goals.directions
            limits = dict(collapse=min(remaining, count-goals.vertices),
                          merge=min(remaining, max(excess, len(current.faces)-goals.faces
                                                   if goals.faces else 0)),
                          align=min(remaining, excess))
            for batch in batches(current, pool, limits, goals):
                if winner is not None and goals.batch_size > 1 and goals.steps > 1:
                    break
                trial = current.copy()
                try:
                    index_mesh(trial)
                    points = list(trial.verts)
                    old = list(trial.faces)
                    apply_batch(trial, batch)
                    index_mesh(trial)
                    if not trial.faces or len(trial.verts)-len(trial.edges)+len(trial.faces) != characteristic:
                        continue
                    # Include removed corners in displacement via nearest survivor.
                    error = 0
                    if goals.preservation:
                        error = displacement(trial, points, positions) / (count*scale**2)
                    # Even perfect direction reduction cannot beat this bound.
                    if goals.cost(len(trial.verts), 0, len(trial.faces)) + goals.preservation*error >= best:
                        continue
                    n = (len(trial.faces) if goals.directions >= len(trial.faces)
                         else direction_count(trial.faces, goals.angle))
                    cost = goals.cost(len(trial.verts), n, len(trial.faces))
                    score = cost + goals.preservation*error
                    if score < best:
                        # Never accept a trial without checking it. Losing
                        # candidates don't need the full polygon checks.
                        if closed and any(e.is_boundary for e in trial.edges):
                            continue
                        validate(trial, {f:n for f,n in zip(old, normals) if f.is_valid})
                        if winner is not None:
                            winner.free()
                        best, winner, accepted = score, trial, len(batch)
                        trial = None
                except (ValueError, RuntimeError):
                    continue
                finally:
                    if trial is not None:
                        trial.free()
            if winner is None:
                break
            current.free()
            current = winner
            edits += accepted
        directions = len(clusters(current.faces, goals.angle))
        v, f, n = original
        if not edits or goals.cost(len(current.verts), directions, len(current.faces)) >= goals.cost(v, n, f):
            return 0, v, n
        # BMesh copies can enumerate newly allocated edges differently.
        # Transfer the actual validated winner instead of replaying indices.
        from ..geometry.transfer import replace_mesh
        replace_mesh(bm, current)
        return edits, len(current.verts), directions
    finally:
        current.free()


def displacement(mesh, points, positions):
    tree = None
    error = 0.0
    for v, p in zip(points, positions):
        if v.is_valid:
            error += (v.co-p).length_squared
        else:
            if tree is None:
                tree = KDTree(len(mesh.verts))
                for w in mesh.verts:
                    tree.insert(w.co, w.index)
                tree.balance()
            error += tree.find(p)[2]**2
    return error


def batches(mesh, pool, limits, goals):
    if goals.batch_size > 1 and goals.steps > 1:
        pending = list(shortlist(mesh, pool, limits))
        # Bound retries on large meshes instead of falling back to
        # thousands of full-mesh copies when no proposal improves the score.
        large = len(mesh.faces) > 256
        for _ in range(3 if large else 12):
            if not pending:
                break
            smaller = []
            for batch in pending:
                yield batch
                if len(batch) > 1:
                    mid = len(batch)//2
                    smaller.extend((batch[:mid], batch[mid:]))
            pending = smaller
        if large:
            return
    for item in pool:
        yield [item]
