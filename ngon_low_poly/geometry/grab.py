"""Local rail selection, endpoint placement and neighbor repair."""
import bmesh
from mathutils import Vector
from .constraints import warped
from .panels import check_triangle, split_bent_panels, tessellate
from .relax import relax_planes
from .topology import commit, index_mesh


def rails(edges, positive):
    # Orient each chain so the same side of consecutive edges is used.
    result = {}
    pending = set(edges)
    while pending:
        seed = min(pending, key=lambda e: e.index)
        stack = [(seed, *seed.verts)]
        while stack:
            edge, a, b = stack.pop()
            if edge not in pending:
                continue
            pending.remove(edge)
            for v, other in ((a, b), (b, a)):
                adjacent = [e for e in v.link_edges if e in edges and e != edge]
                if len(adjacent) > 1:
                    raise ValueError("Slide needs a non-branching edge chain")
                for e in adjacent:
                    w = e.other_vert(v)
                    stack.append((e, w, v) if v == a else (e, v, w))
            loop = next((l for l in edge.link_loops if (l.vert == a) == positive), None)
            if loop:
                for v, w in ((loop.vert, loop.link_loop_prev.vert),
                             (loop.link_loop_next.vert, loop.link_loop_next.link_loop_next.vert)):
                    if not w.select:
                        if v in result and result[v] != w:
                            raise ValueError("No shared slide rail at this corner")
                        result[v] = w
    if len(result) != len({v for e in edges for v in e.verts}):
        raise ValueError("No slide rail on this side")
    return result


def patch_move(bm, mode, offset, amount, adaptive, *, repair="fit", vertex=False, weld=False):
    edges = {e for e in bm.edges if e.select}
    verts = {v for v in bm.verts if v.select} if vertex else {v for e in edges for v in e.verts}
    if not verts:
        raise ValueError("Select a vertex or edge to move")
    if vertex and len(verts) != 1:
        raise ValueError("Select one vertex")
    faces = {f for v in verts for f in v.link_faces}
    split = adaptive and (mode == 'PUSH' or repair == 'split')
    if split:
        original = {v: v.co.copy() for f in faces for v in f.verts}
    # A welded endpoint changes the rings themselves. For other slides
    # retain source diagonals so a new tessellation cannot hide a fold.
    source = (tessellate(bm, faces) if repair == 'split' and
              not (mode == 'SLIDE' and abs(amount) == 1) else None)
    twisted = {f for f in source or () if warped(f)}
    if mode == 'SLIDE' and vertex:
        v, = verts
        if not v.link_edges:
            raise ValueError("Select a connected vertex")
        w = max((e.other_vert(v) for e in v.link_edges),
                key=lambda w: (w.co-v.co).normalized().dot(Vector(offset)))
        destinations = {v: w}
    elif mode == 'SLIDE':
        destinations = rails(edges, amount >= 0)
    elif mode == 'FREE' or Vector(offset).length_squared > 0:
        for v in verts:
            v.co += Vector(offset)
        if mode == 'PUSH' and vertex and adaptive and weld:
            v, = verts
            dest = next((e.other_vert(v) for e in v.link_edges if e.calc_length() < 1e-6), None)
            if dest is not None:
                bmesh.ops.weld_verts(bm, targetmap={v: dest})
                dest.select_set(True)
                bm.select_history.clear()
                bm.select_history.add(dest)
                verts = {dest}
                faces = set(dest.link_faces)
                original = {w: w.co.copy() for f in faces for w in f.verts}
    else:
        for v in verts:
            v.co += v.normal * amount
    if mode == 'SLIDE':
        if abs(amount) >= 1:
            if not adaptive:
                raise ValueError("Enable topology changes to weld at a slide endpoint")
            verts = set(destinations.values())
            bmesh.ops.weld_verts(bm, targetmap=destinations)
            bm.select_history.clear()
            for dest in verts:
                dest.select_set(True)
            if vertex:
                bm.select_history.add(dest)
            else:
                for e in bm.edges:
                    if all(v in verts for v in e.verts):
                        e.select_set(True)
            faces = {f for v in verts for f in v.link_faces}
            index_mesh(bm)
            if split:
                original = {w: w.co.copy() for f in faces for w in f.verts}
        else:
            for v, w in destinations.items():
                v.co = v.co.lerp(w.co, abs(amount))
    bm.normal_update()
    if repair == 'keep':
        return
    bent = [f for f in faces if warped(f)]
    if bent and split:
        if source is not None:
            co = {v: v.co for v in original}
            for tris in source.values():
                for tri in tris:
                    check_triangle(tri, original, co)
            panels = {f: source[f] for f in bent}
        else:
            panels = tessellate(bm, bent)
        split_bent_panels(bm, panels, verts, original, keep_warped=twisted)
    elif bent:
        relax_planes(bm, [f.index for f in faces], True, pinned=verts)


def commit_grab(bm, mode, offset, amount, adaptive, *, vertex, weld):
    """Prefer an intact planar fit, then local splits, then warn on residual warp."""
    def apply(mesh, repair):
        patch_move(mesh, mode, offset, amount, adaptive, repair=repair,
                   vertex=vertex, weld=weld)

    try:
        commit(bm, lambda mesh: apply(mesh, "fit"))
        return True
    except ValueError:
        if mode == 'PUSH':
            raise
    if adaptive:
        try:
            commit(bm, lambda mesh: apply(mesh, "split"),
                   allow_existing_warp=not (mode == 'SLIDE' and abs(amount) == 1))
            return True
        except ValueError:
            if mode == 'SLIDE' and abs(amount) == 1:
                raise
    commit(bm, lambda mesh: apply(mesh, "keep"), planar_indices=set())
    return False
