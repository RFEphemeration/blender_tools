"""BMesh edit transactions. Trial copies keep failed edits out of Edit Mode."""
from math import isfinite
import bmesh
from .planes import Plane
from .constraints import plane, fit
from .intersections import closest_intersection
from mathutils.geometry import intersect_line_line_2d


def index_mesh(bm):
    for seq in (bm.verts, bm.edges, bm.faces):
        seq.index_update()
        seq.ensure_lookup_table()
    bm.normal_update()


def validate(bm, previous):
    if not bm.faces or any(not e.is_manifold and not e.is_boundary for e in bm.edges):
        raise ValueError("Expected a surface without loose or non-manifold edges")
    if any(not v.is_manifold for v in bm.verts):
        raise ValueError("Disconnected or loose vertex")
    validate_patch(bm.edges, bm.faces, previous)


def validate_patch(edges, faces, previous, planar_indices=None):
    for e in edges:
        if e.calc_length() < 1e-6 or (e.is_manifold and not e.is_contiguous):
            raise ValueError("Collapsed edge or inconsistent winding")
    for f in faces:
        n = f.normal
        if not isfinite(f.calc_area()) or f.calc_area() < 1e-10:
            raise ValueError("Degenerate face")
        if f in previous and n.dot(previous[f]) <= 0:
            raise ValueError("Face flipped or rotated too far")
        if len(f.verts) <= 3:
            continue
        origin = f.verts[0].co
        if (planar_indices is None or f.index in planar_indices) and any(
                abs((v.co-origin).dot(n)) > 1e-5 for v in f.verts):
            raise ValueError("Non-planar polygon")
        axis = max(range(3), key=lambda i: abs(n[i]))
        points = [tuple(v.co[i] for i in range(3) if i != axis) for v in f.verts]
        for i, a in enumerate(points):
            for j in range(i+2, len(points)):
                if i == 0 and j == len(points)-1:
                    continue
                if intersect_line_line_2d(points[i-1], a, points[j-1], points[j]):
                    raise ValueError("Self-crossing polygon")


def checked(bm, edit, local=False, planar_indices=None):
    characteristic = len(bm.verts) - len(bm.edges) + len(bm.faces)
    old = {f: f.normal.copy() for f in bm.faces}
    if local:
        positions = {v: v.co.copy() for v in bm.verts}
        boundaries = {f: tuple(f.verts) for f in bm.faces}
    edit(bm)
    index_mesh(bm)
    if characteristic != len(bm.verts) - len(bm.edges) + len(bm.faces):
        raise ValueError("Edit changes surface topology")
    if not local:
        validate(bm, old)
        return
    changed = {v for v in bm.verts if v not in positions or v.co != positions[v]}
    faces = {f for f in bm.faces if tuple(f.verts) != boundaries.get(f)
             or any(v in changed for v in f.verts)}
    affected = changed | {v for f in faces for v in f.verts}
    if any(not v.is_manifold for v in affected):
        raise ValueError("Invalid vertex fan after edit")
    validate_patch({e for f in faces for e in f.edges}, faces, old, planar_indices)


def commit(bm, edit, planar_indices=None):
    index_mesh(bm)
    trial = bm.copy()
    try:
        index_mesh(trial)
        checked(trial, edit, local=True, planar_indices=planar_indices)
    finally:
        trial.free()
    edit(bm)
    index_mesh(bm)


def fit_region(faces, target, strict=False):
    """Prefer preserving every plane. Triangles can flex without warping."""
    try:
        fit(dict.fromkeys(faces, target))
    except ValueError:
        if strict:
            raise
        moves = {}
        for v in {v for f in faces for v in f.verts}:
            fixed = [plane(f) for f in v.link_faces if f not in faces and len(f.verts) > 3]
            moves[v] = closest_intersection(v.co, [target, *fixed])
        for v, point in moves.items():
            v.co = point


def merge(bm, first, second, average, strict=False):
    return merge_faces(bm, bm.faces[first], bm.faces[second], average, strict)


def merge_faces(bm, a, b, average, strict=False):
    shared = set(a.edges).intersection(b.edges)
    if len(shared) != 1:
        raise ValueError("Faces must share one edge")
    edge = shared.pop()
    target = plane(a)
    if average:
        target = Plane.through(a.normal + b.normal, edge.verts[0].co)
    fit_region({a, b}, target, strict)
    boundary = set(a.verts) | set(b.verts)
    bmesh.ops.dissolve_edges(bm, edges=[edge], use_verts=False)
    merged = next((f for f in next(iter(boundary)).link_faces if set(f.verts) == boundary), None)
    if merged is None:
        raise ValueError("Unable to form a single merged polygon")
    return merged
