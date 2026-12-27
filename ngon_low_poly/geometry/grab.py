"""Local rail selection, endpoint placement and neighbor repair."""
from math import isfinite
import bmesh
from mathutils import Vector
from .constraints import warped
from .limits import CONTACT, last_valid, panel_width, check_width
from .panels import checked_tessellation, split_bent_panels, tessellate
from .relax import relax_planes
from .topology import commit, index_mesh, validate_edit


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


def reachable(start):
    from collections import deque
    parents = {start: None}
    queue = deque([start])
    while queue:
        v = queue.popleft()
        for e in sorted(v.link_edges, key=lambda e: e.index):
            w = e.other_vert(v)
            if not e.hide and not w.hide and w not in parents:
                parents[w] = v
                queue.append(w)
    return parents


def snap_weld(bm, v, point):
    from mathutils.geometry import intersect_point_line
    parents = reachable(v)
    dest = next((w for w in parents if w != v and (w.co-point).length < CONTACT), None)
    if dest is None:
        for edge in bm.edges:
            a, b = edge.verts
            if v in edge.verts or a not in parents or b not in parents:
                continue
            q, t = intersect_point_line(point, a.co, b.co)
            if 0 < t < 1 and (q-point).length < CONTACT:
                _, dest = bmesh.utils.edge_split(edge, a, t)
                parents[dest] = min((a,b), key=lambda w: (w.co-v.co).length)
                break
    if dest is None:
        raise ValueError("No visible vertex or edge at the snap position")
    targets = {v: dest}
    if not set(v.link_faces).intersection(dest.link_faces):
        # Collapse the connecting strip to avoid a disconnected vertex fan.
        w = parents[dest]
        while w != v:
            targets[w] = dest
            w = parents[w]
    return targets


def weld_selection(bm, destinations, edges=()):
    """Remap the selected features, never incidental edges between them."""
    survivors = set(destinations.values())
    active = bm.select_history.active
    pairs = []
    for edge in sorted(edges, key=lambda e: (e == active, e.index)):
        a, b = (destinations[v] for v in edge.verts)
        if a != b:
            pairs.append((a, b))
    bmesh.ops.weld_verts(bm, targetmap={v:w for v,w in destinations.items() if v != w})
    index_mesh(bm)
    bm.select_history.clear()
    # BMesh can propagate selection onto adjacent edges during a weld.
    for edge in {e for v in survivors for e in v.link_edges}:
        if edge.select:
            edge.select_set(False)
    for vertex in survivors:
        vertex.select_set(True)
    if not pairs and len(survivors) == 1:
        bm.select_history.add(next(iter(survivors)))
    for pair in pairs:
        edge = bm.edges.get(pair)
        if edge is None:
            raise ValueError("Weld would disconnect the selected chain")
        edge.select_set(True)
        bm.select_history.add(edge)
    return survivors


def grab_selection(bm, vertex, group=False):
    edges = ({e for f in bm.faces if f.select for e in f.edges} if group else
             {e for e in bm.edges if e.select})
    verts = {v for v in bm.verts if v.select} if vertex else {v for e in edges for v in e.verts}
    if not verts:
        raise ValueError("Select a vertex or edge to move")
    if vertex and len(verts) != 1:
        raise ValueError("Select one vertex")
    faces = {f for v in verts for f in v.link_faces}
    return edges, verts, faces


def slide_position(start, end, factor):
    return start.lerp(end, factor) if factor >= 0 else start + (end-start) * factor


def slide_endpoint(vertex, amount):
    return amount == 1 or (not vertex and amount == -1)


def patch_move(bm, mode, offset, amount, adaptive, *, repair="fit", vertex=False, weld=False, extend=False, group=False, positions=None):
    edges, verts, faces = grab_selection(bm, vertex, group)
    split = adaptive and repair == 'split'
    bounded_fit = adaptive and mode == 'PUSH' and not split
    if split or bounded_fit:
        original = {v: v.co.copy() for f in faces for v in f.verts}
    # A welded endpoint changes the rings themselves. For other slides
    # retain source diagonals so a new tessellation cannot hide a fold.
    source = (tessellate(bm, faces) if split and mode != 'PUSH' and
              not (mode == 'SLIDE' and not extend and slide_endpoint(vertex, amount)) else None)
    twisted = {f for f in source or () if warped(f)}
    destinations = None
    if mode == 'SLIDE' and positions is not None:
        for v in verts:
            v.co = positions[v.index]
        if weld and adaptive:
            # Resolve endpoint and edge-collapse contacts only on chosen rails.
            mapping = {v:v for v in verts}
            for v in verts:
                for edge in v.link_edges:
                    w = edge.other_vert(v)
                    if not w.hide and edge.calc_length() < CONTACT and (w not in verts or edge in edges):
                        if w not in verts or w.index < mapping[v].index:
                            mapping[v] = w
            for v in mapping:
                while mapping.get(mapping[v], mapping[v]) != mapping[v]:
                    mapping[v] = mapping[mapping[v]]
            if any(v != w for v,w in mapping.items()):
                destinations = mapping
                source = None
    elif mode == 'SLIDE':
        if vertex:
            v, = verts
            if not v.link_edges:
                raise ValueError("Select a connected vertex")
            direction = Vector(offset)
            w = max((e.other_vert(v) for e in v.link_edges),
                    key=lambda w: (w.co-v.co).normalized().dot(direction))
            destinations = {v: w}
        else:
            destinations = rails(edges, amount >= 0)
        if extend or not slide_endpoint(vertex, amount):
            for v, w in destinations.items():
                v.co = slide_position(v.co, w.co, amount if vertex else (-abs(amount) if extend else abs(amount)))
            destinations = None
        elif not adaptive:
            raise ValueError("Enable topology changes to weld at a slide endpoint")
    elif positions is not None:
        for v in verts:
            v.co = positions[v.index]
    elif mode == 'FREE' or Vector(offset).length_squared > 0:
        delta = Vector(offset)
        if mode == 'PUSH' and vertex and adaptive and weld:
            v, = verts
            destinations = snap_weld(bm, v, v.co + delta)
        else:
            for v in verts:
                v.co += delta
    else:
        for v in verts:
            v.co += v.normal * amount
    if destinations:
        verts = weld_selection(bm, destinations, edges)
        faces = {f for v in verts for f in v.link_faces}
        if split:
            original = {w: w.co.copy() for f in faces for w in f.verts}
    bm.normal_update()
    if repair == 'keep':
        return
    bent = [f for f in faces if warped(f)]
    if bent and split:
        if source is not None:
            co = {v: v.co for v in original}
            for face, tris in source.items():
                source[face] = checked_tessellation(face, tris, original, co)
            panels = {f: source[f] for f in bent}
        else:
            panels = tessellate(bm, bent)
        split_bent_panels(bm, panels, verts, original, keep_warped=twisted)
    elif bent:
        if bounded_fit:
            # Keep panels that are already planar (including Alt's plane)
            # stationary. Avoid turning a small grab into a large refit.
            pins = verts.union(v for f in faces if f not in bent for v in f.verts)
            relax_planes(bm, [f.index for f in bent], True, pinned=pins)
            budget = max((v.co-original[v]).length for v in verts) * .5
            if any((v.co-p).length > budget for v, p in original.items() if v not in verts):
                raise ValueError("Neighbor fit would exceed half the grab distance")
        else:
            relax_planes(bm, [f.index for f in faces], True, pinned=verts)


def commit_grab(bm, mode, offset, amount, adaptive, *, vertex, weld, minimum=0.,
                extend=False, group=False, positions=None, target_normals=None):
    """Prefer an intact planar fit, then local splits, then warn on residual warp."""
    def apply(mesh, repair):
        if minimum:
            _, _, source = grab_selection(mesh, vertex, group)
            widths = {f: panel_width(f) for f in source}
        patch_move(mesh, mode, offset, amount, adaptive, repair=repair,
                   vertex=vertex, weld=weld, extend=extend, group=group, positions=positions)
        if minimum:
            mesh.normal_update()
            _, _, result = grab_selection(mesh, vertex, group)
            for face in result | {f for f in source if f.is_valid} | {f for f in mesh.faces if f.index < 0}:
                check_width(face, minimum, widths.get(face))

    direct = weld or (positions is None and not Vector(offset).length_squared)
    try:
        # A normal extrusion or an explicit weld retains its original
        # local split behavior. View and axis grabs can fit nearby corners.
        if mode == 'PUSH' and adaptive and direct:
            commit(bm, lambda mesh: apply(mesh, "split"))
            return True
        commit(bm, lambda mesh: apply(mesh, "fit"), target_normals=target_normals)
        return True
    except ValueError:
        if mode == 'PUSH' and (not adaptive or direct):
            raise
    if adaptive:
        try:
            commit(bm, lambda mesh: apply(mesh, "split"), target_normals=target_normals,
                   allow_existing_warp=mode != 'PUSH' and not (mode == 'SLIDE' and not extend and slide_endpoint(vertex, amount)))
            return True
        except ValueError:
            if mode == 'PUSH' or mode == 'SLIDE' and not extend and slide_endpoint(vertex, amount):
                raise
    commit(bm, lambda mesh: apply(mesh, "keep"), planar_indices=set())
    return False


def bounded_free_offset(bm, offset, *, vertex):
    """Find a planar fallback for a rejected adaptive grab without editing bm."""
    direction = Vector(offset)
    if not isfinite(direction.length) or direction.length < CONTACT:
        return Vector()

    _, moving, faces = grab_selection(bm, vertex)
    source = tessellate(bm, faces)
    original = {v: v.co.copy() for f in faces for v in f.verts}
    co = original.copy()

    def unfolded(fraction):
        delta = direction * fraction
        for v in moving:
            co[v] = original[v] + delta
        try:
            for face, tris in source.items():
                checked_tessellation(face, tris, original, co)
            return True
        except ValueError:
            return False

    def accepts(fraction):
        try:
            validate_edit(bm, lambda mesh: patch_move(
                mesh, 'FREE', direction * fraction, 0, True, repair='split', vertex=vertex),
                allow_existing_warp=True)
            return True
        except ValueError:
            return False

    # A panel fold rules out the split before any topology has to be built.
    # Winding, collisions with existing diagonals and short edges still need
    # the same transaction check as confirmation.
    # Bracket at the scale of the feature. A tiny chamfer can fold well
    # inside one mouse pixel even when the whole object is in view.
    upper = 1.
    while not unfolded(upper / 2):
        upper /= 2
        if direction.length * upper < CONTACT:
            return Vector()
    upper = last_valid(upper, unfolded, start=upper / 2, steps=12)
    if upper and not accepts(upper):
        upper = last_valid(upper, accepts, steps=12)
    return direction * upper
