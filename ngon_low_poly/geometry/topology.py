"""BMesh edit transactions. Trial copies keep failed edits out of Edit Mode."""
from .limits import CONTACT, MIN_AREA, PLANAR
from math import isfinite
import bmesh
from mathutils import Vector
from .planes import Plane
from .constraints import average_normal, plane, fit, warped, rim_moves, warped_supports, check_warp
from .merge_split import fit_merge_boundary, relax_rim
from mathutils.geometry import intersect_line_line_2d


def index_mesh(bm):
    for seq in (bm.verts, bm.edges, bm.faces):
        seq.index_update()
        seq.ensure_lookup_table()
    bm.normal_update()


def activate_face(bm, face):
    """Make the committed panel the next gesture target in any selection mode."""
    face.select_set(True)
    bm.faces.active = face
    if face in bm.select_history:
        bm.select_history.remove(face)
    bm.select_history.add(face)


def validate(bm, previous):
    if not bm.faces or any(not e.is_manifold and not e.is_boundary for e in bm.edges):
        raise ValueError("Expected a surface without loose or non-manifold edges")
    if any(not v.is_manifold for v in bm.verts):
        raise ValueError("Disconnected or loose vertex")
    validate_patch(bm.edges, bm.faces, previous)


def validate_patch(edges, faces, previous, planar_indices=None, *, retained_warp=()):
    for e in edges:
        if e.calc_length() < CONTACT or (e.is_manifold and not e.is_contiguous):
            raise ValueError("Collapsed edge or inconsistent winding")
    for f in faces:
        n = f.normal
        area = f.calc_area()
        if not isfinite(area) or area < MIN_AREA:
            raise ValueError("Degenerate face")
        if f in previous and n.dot(previous[f]) <= 0:
            raise ValueError("Face flipped or rotated too far")
        if len(f.verts) <= 3:
            continue
        bent = warped(f)
        if bent and f not in retained_warp and (planar_indices is None or f.index in planar_indices):
            raise ValueError("Non-planar polygon")
        axis = max(range(3), key=lambda i: abs(n[i]))
        u, v = ((1, 2), (0, 2), (0, 1))[axis]
        points = [(vert.co[u], vert.co[v]) for vert in f.verts]
        for i, a in enumerate(points):
            for j in range(i+2, len(points)):
                if i == 0 and j == len(points)-1:
                    continue
                hit = intersect_line_line_2d(points[i-1], a, points[j-1], points[j])
                if hit is not None:
                    if bent:
                        # A projected crossing on a warped polygon need
                        # not be an intersection in object space.
                        def depth(k):
                            x, y = points[k-1]
                            dx, dy = points[k][0]-x, points[k][1]-y
                            t = ((hit.x-x)*dx + (hit.y-y)*dy) / max(dx*dx + dy*dy, 1e-20)
                            return f.verts[k-1].co.lerp(f.verts[k].co, t)[axis]
                        if abs(depth(i)-depth(j)) > PLANAR:
                            continue
                    raise ValueError("Self-crossing polygon")


def check_swing(bm, face, positions):
    """With one moving point the unnormalized normal varies linearly."""
    a, b, c = face.verts
    before = (positions[b]-positions[a]).cross(positions[c]-positions[a])
    after = (b.co-a.co).cross(c.co-a.co)
    delta = after-before
    t = max(0., min(1., -before.dot(delta)/max(delta.length_squared, 1e-30)))
    if (before+t*delta).length <= max(2*MIN_AREA, 1e-6*min(before.length, after.length)):
        raise ValueError("Triangle collapses during slide")
    if any(other.normal.dot(face.normal) < -.999999 for e in face.edges
           for other in e.link_faces if other != face):
        raise ValueError("Triangle folds onto neighbor")
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromBMesh(bm)
    for i, j in tree.overlap(tree):
        if i == face.index and set(face.verts).isdisjoint(bm.faces[j].verts):
            raise ValueError("Triangle intersects another face")


def checked(bm, edit, local=False, planar_indices=None, allow_existing_warp=False,
            target_normals=None):
    characteristic = len(bm.verts) - len(bm.edges) + len(bm.faces)
    old = {f: f.normal.copy() for f in bm.faces}
    # An explicit normal transfer may intentionally rotate beyond 90°.
    for index, normal in (target_normals or {}).items():
        old[bm.faces[index]] = normal
    if local:
        positions = {v: v.co.copy() for v in bm.verts}
        boundaries = {f: tuple(f.verts) for f in bm.faces}
        if allow_existing_warp:
            twisted = {f for f in bm.faces if warped(f)}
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
    if allow_existing_warp:
        # A partition may keep a stationary sub-polygon of an already
        # warped panel. New points and moved fragments must still be flat.
        stationary = [set(boundaries[f]) for f in twisted if f in faces]
        planar_indices = {f.index for f in faces
                          if not (f in twisted and tuple(f.verts) == boundaries[f])
                          and (not changed.isdisjoint(f.verts)
                               or not any(ring.issuperset(f.verts) for ring in stationary))}
        # face_split reuses one source face. Its average normal is not
        # the original normal of that fragment. The merge fit verifies
        # orientation against each original triangle before splitting.
        for f in faces & twisted:
            if tuple(f.verts) != boundaries[f]:
                old.pop(f, None)
    if len(changed) == 1:
        for f in faces:
            if (len(f.verts) == 3 and tuple(f.verts) == boundaries.get(f)
                    and f in old and f.normal.dot(old[f]) <= 0):
                check_swing(bm, f, positions)
                old.pop(f)
    validate_patch({e for f in faces for e in f.edges}, faces, old, planar_indices)


def validate_edit(bm, edit, planar_indices=None, *, allow_existing_warp=False, target_normals=None):
    """Test an edit against the full mesh without applying it to the source."""
    index_mesh(bm)
    trial = bm.copy()
    try:
        index_mesh(trial)
        checked(trial, edit, local=True, planar_indices=planar_indices,
                allow_existing_warp=allow_existing_warp, target_normals=target_normals)
        return len(trial.faces)
    finally:
        trial.free()


def commit(bm, edit, planar_indices=None, *, allow_existing_warp=False, target_normals=None):
    validate_edit(bm, edit, planar_indices, allow_existing_warp=allow_existing_warp,
                  target_normals=target_normals)
    edit(bm)
    index_mesh(bm)


def fit_region(faces, target, strict=False):
    """Prefer preserving every plane. Triangles can flex without warping."""
    try:
        fit(dict.fromkeys(faces, target))
    except ValueError:
        if strict:
            raise
        moves = rim_moves(dict.fromkeys(faces, target), {})
        for v, point in moves.items():
            v.co = point


def merge_region(bm, indices, active, average, strict=False, *, strategy="fixed"):
    """Dissolve a single disk in one pass, then fit only its surviving rim."""
    faces = [bm.faces[i] for i in indices]
    region = set(faces)
    edges = {e for f in faces for e in f.edges}
    if any(not e.is_boundary and not (e.is_manifold and e.is_contiguous) for e in edges):
        raise ValueError("Merge needs manifold edges and consistent face winding")
    pending = [faces[0]]
    seen = set(pending)
    while pending:
        for e in pending.pop().edges:
            for f in e.link_faces:
                if f in region and f not in seen:
                    seen.add(f)
                    pending.append(f)
    if seen != region:
        raise ValueError("Select one edge-connected region of faces")
    rim = [e for e in edges if sum(f in region for f in e.link_faces) == 1]
    boundary = {v for e in rim for v in e.verts}
    vertices = {v for f in faces for v in f.verts}
    if (len(boundary) < 3 or len(rim) != len(boundary)
            or len(vertices) - len(edges) + len(faces) != 1):
        raise ValueError("Merge needs one outer boundary without holes or pinched corners")
    pair = len(faces) == 2 and len(edges) - len(rim) == 1
    if pair and strategy == "fixed":
        first, second = faces
        if second.index == active:
            first, second = second, first
        return merge_faces(bm, first, second, average, strict)
    if average:
        normal = average_normal(faces)
        if pair:
            center = (edges - set(rim)).pop().verts[0].co
        else:
            center = sum((v.co for v in sorted(boundary, key=lambda v: v.index)), Vector()) / len(boundary)
        target = Plane.through(normal, center)
    else:
        target = plane(bm.faces[active])
    if strategy == "hinge":
        if not pair or any(warped(f) for f in faces):
            raise ValueError("Hinge requires two flat panels")
        seed = {}
        shared = next(iter(edges-set(rim)))
        origin = shared.verts[0].co.copy()
        for panel in faces:
            rotation = panel.normal.rotation_difference(Vector(target.normal))
            for v in panel.verts:
                if v not in shared.verts:
                    seed[v] = origin + rotation @ (v.co-origin)
    result = bmesh.ops.dissolve_faces(bm, faces=faces, use_verts=False)['region']
    if len(result) != 1 or set(result[0].verts) != boundary:
        raise ValueError("Unable to form one polygon from the selection")
    face = result[0]
    if strategy == "hinge":
        relax_rim(bm, face, target, partial=True, seed=seed)
    elif strategy == "bridge":
        soft = warped_supports({g for v in face.verts for g in v.link_faces if g != face})
        limit = None
        if soft:
            # Reject distant intersections for almost coplanar merges.
            gap = max(abs(Vector(target.normal).dot(v.co)-target.offset) for v in face.verts)
            limit = max(4*gap, .05*max(e.calc_length() for e in face.edges))
        moves = rim_moves({face:target}, soft, limit=limit)
        check_warp(soft, moves)
        for v, point in moves.items():
            v.co = point
    elif strategy == "translate":
        from .merge_split import translate_panels
        translate_panels(face, target)
    elif strategy == "collapse":
        # Only consume a short outer edge of a sliver, never a broad panel.
        edge = min(face.edges, key=lambda e: (e.calc_length(), e.index))
        if len(face.verts) < 4 or edge.calc_length() > .15 * max(e.calc_length() for e in face.edges):
            raise ValueError("No short rim edge to collapse")
        a, b = sorted(edge.verts, key=lambda v: abs(Vector(target.normal).dot(v.co)-target.offset))
        bmesh.ops.weld_verts(bm, targetmap={b:a})
        boundary.remove(b)
        face = next((f for f in a.link_faces if set(f.verts) == boundary), None)
        if face is None:
            raise ValueError("Collapse lost the selected face")
        bm.normal_update()
        if average:
            fit_merge_boundary(bm, face, target, flex=True)
        else:
            relax_rim(bm, face, target)
    elif strategy in {"relax", "partial", "common"}:
        relax_rim(bm, face, target, partial=strategy == "partial", common_plane=strategy == "common")
    elif strategy in {"warped", "split"}:
        fit_merge_boundary(bm, face, target, flex=strategy == "split", keep_stationary=pair)
    else:
        fit_region({face}, target, strict)
    face.normal_update()
    alignment = face.normal.dot(Vector(target.normal))
    if face.calc_area() < MIN_AREA:
        raise ValueError("Merged boundary collapsed to zero area")
    if alignment <= 0:
        raise ValueError("Merged boundary reversed winding")
    if alignment < .99999:
        raise ValueError(f"Merged normal misses the target (dot {alignment:.6g})")
    return face


def merge_faces(bm, a, b, average, strict=False):
    shared = set(a.edges).intersection(b.edges)
    if len(shared) != 1:
        raise ValueError("Faces must share one edge")
    edge = shared.pop()
    target = plane(a)
    if average:
        target = Plane.through(average_normal((a, b)), edge.verts[0].co)
    fit_region({a, b}, target, strict)
    boundary = set(a.verts) | set(b.verts)
    bmesh.ops.dissolve_edges(bm, edges=[edge], use_verts=False)
    merged = next((f for f in next(iter(boundary)).link_faces if set(f.verts) == boundary), None)
    if merged is None:
        raise ValueError("Unable to form a single merged polygon")
    return merged
