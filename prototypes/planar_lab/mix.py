"""Bounded, best-effort face-count ratios for an opt-in Make planar pass."""
from math import radians
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from cleanup import protected, scale, signature
from ngon_low_poly.geometry.constraints import warped
from ngon_low_poly.geometry.topology import index_mesh, validate_patch
from ngon_low_poly.geometry.transfer import replace_mesh


def kind(size):
    return min(size-3, 2)


def counts(bm):
    result = [0,0,0]
    for f in bm.faces:
        result[kind(len(f.verts))] += 1
    return result


def score(numbers, target):
    n = sum(numbers)
    return sum(abs(x/n-y) for x,y in zip(numbers,target))


def change(numbers, old, new):
    result = numbers.copy()
    for size in old:
        result[kind(size)] -= 1
    for size in new:
        result[kind(size)] += 1
    return result


def align(edge, limit):
    """Fit the two panels together only when their neighbors remain valid."""
    a,b = edge.link_faces
    verts = set(a.verts) | set(b.verts)
    if len(verts)!=len(a.verts)+len(b.verts)-2:
        return False
    normal = (a.normal*a.calc_area()+b.normal*b.calc_area()).normalized()
    center = sum((v.co for v in verts),Vector())/len(verts)
    # Anchor vertices already supporting another panel. Flexible triangles
    # can then rotate without disturbing a neighbor's plane.
    anchors = sorted((v for v in verts if any(len(f.verts)>3 and f not in (a,b)
                                               for f in v.link_faces)),key=lambda v:v.index)
    if anchors:
        center = anchors[0].co.copy()
    if len(anchors)>=2:
        axis = (anchors[1].co-center).normalized()
        normal = (normal-axis*axis.dot(normal)).normalized()
        if len(anchors)>=3:
            n = axis.cross(anchors[2].co-center).normalized()
            if n.length:
                normal = n if n.dot(normal)>0 else -n
    offsets = {v:normal.dot(v.co-center) for v in verts}
    if any(abs(offsets[v])>1e-6 for v in anchors):
        return False
    for v in anchors:
        offsets[v] = 0
    if max(map(abs,offsets.values())) > limit:
        return False
    patch = {a,b} | {f for v in verts if offsets[v] for f in v.link_faces}
    old = {f:f.normal.copy() for f in patch}
    original = {v:v.co.copy() for v in verts}
    for v,d in offsets.items():
        v.co -= normal*d
    for f in patch:
        f.normal_update()
    try:
        validate_patch({e for v in verts for e in v.link_edges}, patch, old)
        if any(f.normal.dot(n)<.94 for f,n in old.items()):
            raise ValueError('Excessive change')
    except ValueError:
        for v,co in original.items():
            v.co = co
        for f in patch:
            f.normal_update()
        return False
    return True


def optimize(bm, target):
    limit = scale(bm)*.08
    bent = [f for f in bm.faces if warped(f)]
    if bent and target[0]==1:
        bmesh.ops.triangulate(bm,faces=bent,quad_method='BEAUTY',ngon_method='BEAUTY')
    index_mesh(bm)
    numbers = counts(bm)
    for _ in range(6):
        previous = numbers
        # Use existing tessellation diagonals, including on concave panels.
        diagonals = {}
        for tri in bm.calc_loop_triangles():
            face = tri[0].face
            if len(face.verts)>3 and not warped(face):
                for i,loop in enumerate(tri):
                    a,b = loop.vert,tri[i-1].vert
                    if not bm.edges.get((a,b)):
                        diagonals.setdefault(face,[]).append((a,b))
        for face, options in diagonals.items():
            ring = list(face.verts)
            n = len(ring)
            for a,b in options:
                if bm.edges.get((a,b)):
                    continue
                d = abs(ring.index(a)-ring.index(b))
                next_counts = change(numbers,[n],[d+1,n-d+1])
                if score(next_counts,target) < score(numbers,target)-1e-10:
                    bmesh.utils.face_split(face,a,b)
                    numbers = next_counts
                    break
        bm.normal_update()
        edges = sorted((e.calc_face_angle(),i,e) for i,e in enumerate(bm.edges)
                       if e.is_manifold and e.is_contiguous and not protected(e))
        for angle,_,e in edges:
            if angle > radians(15):
                break
            if not e.is_valid or not e.is_manifold or protected(e) or e.calc_face_angle()>radians(15):
                continue
            a,b = [len(f.verts) for f in e.link_faces]
            next_counts = change(numbers,[a,b],[a+b-2])
            bridge = a == b == 3 and numbers[2]/sum(numbers)<target[2]
            if score(next_counts,target)>=score(numbers,target)-1e-10 and not bridge:
                continue
            if align(e,limit):
                bmesh.ops.dissolve_edges(bm,edges=[e],use_verts=False)
                numbers = next_counts
        if numbers==previous:
            break
    index_mesh(bm)


def contacts(bm):
    # Count intersecting tessellation pairs, independent of polygon grouping.
    tris = [[l.vert.index for l in tri] for tri in bm.calc_loop_triangles()]
    tree = BVHTree.FromPolygons([v.co for v in bm.verts],tris,all_triangles=True)
    return sum(i<j and set(tris[i]).isdisjoint(tris[j]) for i,j in tree.overlap(tree))


def apply_mix(bm, config, warnings, name):
    target = [config[k]/100 for k in ('tris','quads','ngons')]
    trial = bm.copy()
    try:
        optimize(trial,target)
        before,after = signature(bm), signature(trial)
        if (before[0]!=after[0] or any(after[k]>before[k] for k in (1,2,4))
                or contacts(trial)>contacts(bm)
                or any(not e.link_faces for e in trial.edges)):
            raise ValueError('topology or intersection check failed')
        validate_patch(trial.edges,trial.faces,{},retained_warp=set(trial.faces))
        if score(counts(trial),target) < score(counts(bm),target)-1e-10:
            replace_mesh(bm,trial)
    except (ValueError,RuntimeError) as exc:
        warnings.append(f'{name}: retained original face mix ({exc})')
    finally:
        trial.free()
