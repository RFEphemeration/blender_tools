"""Conservative, object-local cleanup and world-space preview diagnostics."""
from math import radians
from statistics import median

import bmesh
from mathutils.bvhtree import BVHTree
from mathutils.geometry import intersect_line_line
from ngon_low_poly.geometry.topology import index_mesh, validate_patch
from ngon_low_poly.geometry.constraints import warped


def scale(bm):
    lengths = [e.calc_length() for e in bm.edges if e.link_faces and e.calc_length()]
    return median(lengths) if lengths else 1.


def width(f):
    return 2 * f.calc_area() / max(1e-30, max(e.calc_length() for e in f.edges))


def crossing(face, epsilon):
    """Only proper interior contacts in 3D, never projected crossings."""
    if len(face.verts) < 4:
        return
    points = [v.co for v in face.verts]
    for i, a in enumerate(points):
        for j in range(i+2, len(points)):
            if not i and j == len(points)-1:
                continue
            b, c, d = points[i-1], points[j-1], points[j]
            pair = intersect_line_line(b, a, c, d)
            if pair and (pair[0]-pair[1]).length <= epsilon:
                p = pair[0]
                if (p-a).dot(p-b) < -epsilon**2 and (p-c).dot(p-d) < -epsilon**2:
                    return i, j, p


def intersections(bm, pieces=None):
    if not bm.faces:
        return set()
    tree = BVHTree.FromBMesh(bm)
    hits = set()
    for i,j in tree.overlap(tree):
        if i == j or not set(bm.faces[i].verts).isdisjoint(bm.faces[j].verts):
            continue
        if pieces is not None and pieces[i]!=pieces[j]:
            continue
        hits.update((i,j))
    return hits


def diagnose(bm, limit):
    unit = scale(bm)
    pieces = {}
    for face in bm.faces:
        if face.index in pieces:
            continue
        queue = [face]
        pieces[face.index] = face.index
        for current in queue:
            for edge in current.edges:
                for other in edge.link_faces:
                    if other.index not in pieces:
                        pieces[other.index] = face.index
                        queue.append(other)
    hits = intersections(bm, pieces)
    contacts = intersections(bm) - hits
    flags = {}
    for f in bm.faces:
        if crossing(f, unit*1e-6) or f.calc_area() <= unit**2*1e-12:
            flags[f.index] = 'invalid'
        elif f.index in hits:
            flags[f.index] = 'overlap'
        elif len(f.verts)==3 and width(f) < unit*limit/100:
            flags[f.index] = 'sliver'
        elif warped(f):
            flags[f.index] = 'warp'
        elif f.index in contacts:
            flags[f.index] = 'contact'
    edges = [[v.index for v in e.verts] for e in bm.edges
             if not e.is_manifold or not e.is_contiguous]
    verts = [v.index for v in bm.verts if not v.is_manifold]
    return dict(flags=flags, edges=edges, verts=verts)


def strip(bm):
    for e in list(bm.edges):
        if not e.link_faces:
            bm.edges.remove(e)
    for v in list(bm.verts):
        if not v.link_edges:
            bm.verts.remove(v)


def untangle(bm, unit):
    # Swapping boundary edges on a shared shell would tear neighboring faces.
    for f in list(bm.faces):
        if any(len(v.link_faces)!=1 for v in f.verts):
            continue
        hit = crossing(f, unit*1e-6)
        if not hit:
            continue
        i,j,_ = hit
        loop = list(f.verts)
        loop[i:j] = reversed(loop[i:j])
        new = bm.faces.new(loop, f)
        new.normal_update()
        if new.normal.dot(f.normal)<0:
            new.normal_flip()
        try:
            validate_patch([], [new], {})
        except ValueError:
            bm.faces.remove(new)
        else:
            bm.faces.remove(f)
    strip(bm)


def protected(e):
    return (e.seam or not e.smooth or len(e.link_faces)>2 or
            len({f.material_index for f in e.link_faces})>1)


def simplify_local(bm, config, unit):
    short = unit*config['short']/100
    thin = unit*config['width']/100
    weld = unit*config['merge']/100
    angle = radians(config['straight'])
    targets = {}
    used = set()
    for f in list(bm.faces):
        if not f.is_valid or len(f.verts)!=3 or width(f)>thin:
            continue
        # Prefer absorbing a flat sliver across its long side.
        for e in sorted(f.edges, key=lambda e:-e.calc_length()):
            if protected(e) or not e.is_contiguous or len(e.link_faces)!=2:
                continue
            other = next(g for g in e.link_faces if g!=f)
            if f.normal.dot(other.normal) > .999999 and not warped(other):
                bmesh.ops.dissolve_edges(bm, edges=[e], use_verts=False)
                break
        else:
            e = min(f.edges,key=lambda e:e.calc_length())
            if e.calc_length() <= max(short,thin*3):
                used.add(e)
    blocked = set()
    for e in sorted(bm.edges,key=lambda e:e.calc_length()):
        if e not in used and e.calc_length()>short:
            continue
        a,b = sorted(e.verts,key=lambda v:len(v.link_edges))
        if (a in blocked or b in blocked or a.is_boundary != b.is_boundary or
                any(protected(x) for x in a.link_edges)):
            continue
        targets[a] = b
        blocked.update((a,b))
    if targets:
        bmesh.ops.weld_verts(bm,targetmap=targets)
    if weld:
        # Search within connected components only.
        unseen = set(bm.verts)
        while unseen:
            group = [unseen.pop()]
            for v in group:
                for e in v.link_edges:
                    w = e.other_vert(v)
                    if w in unseen:
                        unseen.remove(w)
                        group.append(w)
            safe = [v for v in group if not any(protected(e) for e in v.link_edges)]
            if len(safe)>1:
                bmesh.ops.remove_doubles(bm,verts=safe,dist=weld)
    degenerate = {e for f in bm.faces if f.calc_area() <= unit**2*1e-12
                  for e in f.edges if not protected(e)}
    if degenerate:
        bmesh.ops.dissolve_degenerate(bm, edges=list(degenerate), dist=unit*1e-6)
    straight = [v for v in bm.verts if len(v.link_edges)==2 and
                not any(protected(e) for e in v.link_edges) and
                v.calc_edge_angle(4.) <= angle]
    if straight:
        bmesh.ops.dissolve_verts(bm,verts=straight)
    strip(bm)


def signature(bm):
    return (len(bm.verts)-len(bm.edges)+len(bm.faces),
            sum(not v.is_manifold for v in bm.verts),
            sum(warped(f) for f in bm.faces), len(intersections(bm)),
            sum(bool(crossing(f,1e-6)) for f in bm.faces))


def clean(obj, config, warnings):
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        strip(bm)
        index_mesh(bm)
        unit = scale(bm)
        if config['repair']:
            untangle(bm, unit)
        index_mesh(bm)
        for _ in range(3):
            trial = bm.copy()
            try:
                old = {f:f.normal.copy() for f in trial.faces if f.calc_area()>0}
                simplify_local(trial, config, unit)
                if len(trial.verts)==len(bm.verts) and len(trial.faces)==len(bm.faces):
                    break
                index_mesh(trial)
                before, after = signature(bm), signature(trial)
                if (not trial.faces or before[0]!=after[0] or
                        any(b>a for a,b in zip(before[1:],after[1:])) or
                        any(f.is_valid and f.normal.dot(n)<=0 for f,n in old.items())):
                    warnings.append(f"{obj.name}: skipped risky cleanup pass")
                    break
                bm,trial = trial,bm
            finally:
                trial.free()
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()
