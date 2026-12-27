"""Local, reversible sculpt edits on a copy of the input edit mesh."""
from math import cos, radians
from random import Random
import bmesh

from .topology import index_mesh, validate_patch
from ..simplification.normal_clustering import direction_count
from ..simplification.reduction import independent_edges


def paintable(face):
    return not (face.hide or any(e.hide for e in face.edges) or any(v.hide for v in face.verts))


def protected(v):
    if v.hide or not v.is_manifold or v.is_boundary:
        return True
    if any(e.hide or e.seam or not e.smooth for e in v.link_edges):
        return True
    return len({f.material_index for f in v.link_faces}) > 1


def counts(faces):
    return (len({v for f in faces for v in f.verts}), len(faces),
            direction_count(faces, radians(.1)))


def project_pair(a, b, mobile):
    """Fit one bevel-free polygon while pinning its rim and other n-gons."""
    vertices = set(a.verts) | set(b.verts)
    free = {v for v in vertices if v in mobile and
            all(len(f.verts) == 3 or f in (a,b) for f in v.link_faces)}
    fixed = sorted(vertices-free, key=lambda v: v.index)
    n = (a.normal+b.normal).normalized()
    origin = fixed[0].co if fixed else (a.calc_center_median()+b.calc_center_median())*.5
    if len(fixed) >= 2:
        axis = (fixed[1].co-origin).normalized()
        n = (n-axis*n.dot(axis)).normalized()
        for v in fixed[2:]:
            candidate = axis.cross(v.co-origin)
            if candidate.length > 1e-6:
                n = candidate.normalized()
                if n.dot(a.normal) < 0:
                    n.negate()
                break
    if n.dot(a.normal) < .8 or n.dot(b.normal) < .8:
        return None
    if any(abs(n.dot(v.co-origin)) > 2e-6 for v in fixed):
        return None
    return {v: v.co-n*n.dot(v.co-origin) for v in free}


def merge_pass(bm, patch, mobile, limit, threshold):
    ranked = []
    for edge in {e for f in patch for e in f.edges}:
        if not edge.is_manifold or edge.seam or not edge.smooth:
            continue
        a,b = edge.link_faces
        if a not in patch or b not in patch or a.material_index != b.material_index:
            continue
        similarity = a.normal.dot(b.normal)
        if similarity >= threshold - 1e-7:
            ranked.append((-similarity, edge.index, edge))
    chosen, used, moves = [], set(), {}
    for _, _, edge in sorted(ranked):
        a,b = edge.link_faces
        if not used.isdisjoint((a,b)) or len(set(a.verts) & set(b.verts)) != 2:
            continue
        proposed = project_pair(a,b,mobile)
        if proposed is None:
            continue
        chosen.append(edge)
        moves.update(proposed)
        # A pinned corner of this pair might be free for another pair.
        # Protect the entire new polygon until the next pass.
        for v in set(a.verts) | set(b.verts):
            used.update(v.link_faces)
        if len(chosen) >= limit:
            break
    if not chosen:
        return False
    for v, co in moves.items():
        v.co = co
    bmesh.ops.dissolve_edges(bm, edges=chosen, use_verts=False)
    index_mesh(bm)
    return True


def sculpt(bm, weights, settings, variation):
    """Weights address original polygon indices. The caller owns the trial."""
    index_mesh(bm)
    patch = {bm.faces[i] for i,w in weights.items() if w > 0 and paintable(bm.faces[i])}
    if not patch:
        raise ValueError("Paint a surface first")
    outside = set(bm.faces)-patch
    vertices = {v for f in patch for v in f.verts}
    mobile = {v for v in vertices if not protected(v) and all(f in patch for f in v.link_faces)}
    pinned = {v:v.co.copy() for v in vertices-mobile}
    initial = counts(patch)
    original_normals = {f:f.normal.copy() for f in patch}
    euler = len(bm.verts)-len(bm.edges)+len(bm.faces)
    target_v = max(3, round(initial[0]*settings.vertex_ratio))
    if variation:
        strength = {v:max(weights[f.index] for f in v.link_faces) for v in mobile}
        if not mobile:
            # A single polygon has no free vertex. Introduce an interior
            # point without disturbing any of its boundary edges.
            for f in sorted(patch, key=lambda face: face.index):
                w = weights[f.index]
                result = bmesh.ops.poke(bm, faces=[f], center_mode='MEAN')
                for v in result['verts']:
                    mobile.add(v)
                    strength[v] = w
            patch = set(bm.faces)-outside
    if variation or (target_v < initial[0] and mobile):
        polygons = [f for f in patch if len(f.verts) > 3]
        if polygons:
            bmesh.ops.triangulate(bm, faces=polygons)
        index_mesh(bm)
        patch = set(bm.faces)-outside
    if variation:
        rng = Random(settings.seed)
        moves = {}
        for v in sorted(mobile, key=lambda v:v.index):
            scale = min(e.calc_length() for e in v.link_edges)
            moves[v] = v.normal * (rng.uniform(-1,1)*settings.noise*strength[v]*scale)
        for v, delta in moves.items():
            v.co += delta
        index_mesh(bm)

    # Ratios for facets describe the triangulated, randomized patch.
    base = counts(patch) if variation else initial
    target_v, target_f, target_n = [max(minimum, round(n*r)) for n,r,minimum in
        zip(base, (settings.vertex_ratio,settings.face_ratio,settings.normal_ratio), (3,1,1))]
    while len({v for f in patch for v in f.verts}) > target_v:
        mobile = {v for v in mobile if v.is_valid}
        edges = independent_edges(bm, len({v for f in patch for v in f.verts})-target_v, mobile)
        if not edges:
            break
        bmesh.ops.collapse(bm, edges=edges, uvs=True)
        index_mesh(bm)
        patch = set(bm.faces)-outside

    for _ in range(12):
        limit = max(len(patch)-target_f, direction_count(patch, radians(.1))-target_n)
        if limit <= 0 or not merge_pass(bm, patch, mobile, limit, cos(settings.merge_angle)):
            break
        patch = set(bm.faces)-outside

    if any(not f.is_valid for f in outside) or any(not v.is_valid or v.co != p for v,p in pinned.items()):
        raise ValueError("Stroke would move the protected boundary")
    if not patch or len(bm.verts)-len(bm.edges)+len(bm.faces) != euler:
        raise ValueError("Stroke would break surface topology")
    if any(not v.is_manifold for f in patch for v in f.verts):
        raise ValueError("Stroke would disconnect a corner")
    validate_patch({e for f in patch for e in f.edges}, patch, original_normals)
    return initial, counts(patch)
