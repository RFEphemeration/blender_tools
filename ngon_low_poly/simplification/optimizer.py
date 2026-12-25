from .normal_clustering import clusters
from .candidates import candidates
from ..geometry.topology import index_mesh, checked, validate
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
        for _ in range(goals.steps):
            groups = clusters(current.faces, goals.angle)
            count = len(current.verts)
            best = goals.cost(count, len(groups), len(current.faces))
            if not best:
                break
            winner = None
            for edit in candidates(current, groups, count > goals.vertices,
                                   len(groups) > goals.directions,
                                   0 < goals.faces < len(current.faces), goals.merge_angle):
                trial = current.copy()
                try:
                    index_mesh(trial)
                    points = {v: v.co.copy() for v in trial.verts}
                    checked(trial, edit)
                    if closed and any(e.is_boundary for e in trial.edges):
                        continue
                    # Include removed corners in displacement via nearest survivor.
                    error = sum((v.co-p).length_squared if v.is_valid else
                                min((w.co-p).length_squared for w in trial.verts)
                                for v, p in points.items()) / (count*scale**2)
                    cost = goals.cost(len(trial.verts), len(clusters(trial.faces, goals.angle)),
                                      len(trial.faces))
                    score = cost + goals.preservation*error
                    if score < best:
                        if winner is not None:
                            winner.free()
                        best, winner = score, trial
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
            edits += 1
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
