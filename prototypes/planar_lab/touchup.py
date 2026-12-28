"""Reference-driven local edits. Targets measured on torus touchup.blend."""
from collections import Counter
from math import radians

import bmesh
from mathutils import Vector
from cleanup import protected, scale, width
from mix import contacts, counts
from ngon_low_poly.geometry.constraints import plane, warped
from ngon_low_poly.geometry.intersections import closest_intersection
from ngon_low_poly.geometry.planes import Plane
from ngon_low_poly.geometry.topology import index_mesh, validate_patch
from ngon_low_poly.geometry.transfer import replace_mesh


def notches(face):
    # An inward turn must be clearly distinct from a collinear edge split.
    if len(face.verts)<6:
        return 0
    return sum(not l.is_convex and l.calc_angle()<radians(170) for l in face.loops)


def quad_runs(bm):
    """A quad continues a strip across opposite edges, in either direction."""
    links = {}
    for face in bm.faces:
        if len(face.verts)==4:
            a,b,c,d = face.edges
            for x,y in ((a,c),(b,d)):
                links.setdefault(x,[]).append(y)
                links.setdefault(y,[]).append(x)
    runs = []
    while links:
        edge, adjacent = links.popitem()
        degree = len(adjacent)
        for other in adjacent:
            if other in links:
                more = links.pop(other)
                degree += len(more)
                adjacent.extend(more)
        if degree>=6:
            runs.append(degree//2)
    return runs


def square_strength(v):
    """Measure the four face corners, including on curved surfaces and n-gons."""
    if len(v.link_edges)!=4 or len(v.link_faces)!=4 or not v.is_manifold:
        return 0.
    deviation = max(abs(loop.calc_angle()-radians(90)) for loop in v.link_loops)
    # Smooth falloff keeps near misses from becoming attractive stopping points.
    return max(0.,1-(deviation/radians(35))**2)


SQUARE_CUTOFF = 1-(25/35)**2


def quad_groups(bm):
    """Edge-connected components, including turns and branches."""
    remaining = {f for f in bm.faces if len(f.verts)==4}
    while remaining:
        group = [remaining.pop()]
        degrees = {}
        for f in group:
            neighbors = {g for e in f.edges for g in e.link_faces
                         if g!=f and len(g.verts)==4}
            degrees[f] = len(neighbors)
            for g in neighbors:
                if g in remaining:
                    remaining.remove(g)
                    group.append(g)
        yield degrees


def features(bm):
    numbers = counts(bm)
    n = max(1,len(bm.faces))
    triangles = {f for f in bm.faces if len(f.verts)==3}
    touching = sum(any(len(other.verts)>=5 for e in f.edges for other in e.link_faces)
                   for f in triangles)
    largest = 0
    while triangles:
        group = [triangles.pop()]
        for face in group:
            for e in face.edges:
                for other in e.link_faces:
                    if other in triangles:
                        triangles.remove(other)
                        group.append(other)
        largest = max(largest,len(group))
    area = sum(f.calc_area() for f in bm.faces)
    turns = [notches(f) for f in bm.faces if len(f.verts)>=6]
    runs = quad_runs(bm)
    squares = [square_strength(v) for v in bm.verts]
    groups = [(len(group),sum(d>=3 for d in group.values())) for group in quad_groups(bm)]
    return dict(largestGroup=max((size for size,_ in groups), default=0),
                crowded=sum(c for _,c in groups),
                grouping=sum(max(0,size-6)+2*c for size,c in groups)/max(1,len(bm.verts)),
                square=sum(x>=SQUARE_CUTOFF for x in squares),
                regularity=sum(squares)/max(1,len(squares)), runs=len(runs), longest=max(runs,default=0),
                repetition=sum((length-2)**1.5 for length in runs)/n,
                large=len(turns), concave=sum(bool(x) for x in turns),
                notches=sum(turns), faces=n, mix=[x/n for x in numbers],
                coverage=sum(f.calc_area() for f in bm.faces if len(f.verts)>=5)/max(area,1e-20),
                complex=sum(len(f.verts)>=6 for f in bm.faces)/n,
                bridges=touching/max(1,numbers[0]), patch=largest,
                simple=sum(len(v.link_edges) in (3,4) for v in bm.verts)/max(1,len(bm.verts)),
                hubs=sum(max(0,len(v.link_edges)-5)**2 for v in bm.verts)/max(1,len(bm.verts)))


def loss(x, emphasis=1, strips=0, square=0, groups=0):
    # Structural targets are one-sided so an already small patch needn't grow.
    mix = sum(abs(a-b/188) for a,b in zip(x['mix'],(89,49,50)))
    inward = (max(0,20/188-x['concave']/x['faces']) +
              .5*max(0,32/188-x['notches']/x['faces']))
    return (groups*x["grouping"] + square*x["regularity"] + strips*x["repetition"]
            + 2.5*emphasis*inward + mix + abs(x['coverage']-.5541) + .25*abs(x['complex']-27/188)
            + .75*max(0,79/89-x['bridges']) + .6*max(0,144/196-x['simple'])
            + .35*max(0,x['hubs']-14/196) + .28*max(0,x['patch']-12)/max(12,x['patch']))


def strip_diagonals(bm):
    # Test interior quads first, before the general search exhausts its budget.
    for face in bm.faces:
        if len(face.verts)!=4:
            continue
        neighbors = [any(f!=face and len(f.verts)==4 for f in e.link_faces) for e in face.edges]
        if (neighbors[0] and neighbors[2]) or (neighbors[1] and neighbors[3]):
            for i in range(2):
                yield 'split', face.verts[i].index,face.verts[i+2].index


def group_diagonals(bm):
    # Prioritize branching points, then the interiors of oversized chains.
    options = []
    for group in quad_groups(bm):
        for face,degree in group.items():
            if degree>=3 or (len(group)>6 and degree==2):
                options.append((-degree,-len(group),face.index,face))
    for _,_,_,face in sorted(options):
        for i in range(2):
            yield 'split',face.verts[i].index,face.verts[i+2].index


def candidates(bm, angle, emphasis, strips, square, groups):
    edges = []
    flips = []
    for e in bm.edges:
        if not e.is_contiguous or not e.is_manifold or protected(e):
            continue
        a,b = e.link_faces
        if e.calc_face_angle()>angle or len(a.verts)+len(b.verts)>14:
            continue
        x,y = sorted(v.index for v in e.verts)
        hubs = sum(max(0,len(v.link_edges)-4) for v in e.verts)
        # Joining along an edge adds the two interior angles at each end.
        # Only prioritize predicted notches on locally convex input corners.
        junction = sum(square_strength(v) for v in e.verts) if square else 0
        bonus = .16*square*junction
        if len(a.verts)+len(b.verts)>=8:
            for v in e.verts:
                loops = [l for l in v.link_loops if l.face in (a,b)]
                if all(l.is_convex for l in loops) and sum(l.calc_angle() for l in loops)>radians(190):
                    bonus += .16*emphasis
        edges.append((e.calc_face_angle()-.06*hubs-bonus,x,y))
        if len(a.verts)==len(b.verts)==3 and (hubs or junction):
            flips.append((-hubs,x,y))
    if groups:
        yield from group_diagonals(bm)
    if square:
        # Try a diagonal incident to the junction, even on a non-quad panel.
        options = set()
        for tri in bm.calc_loop_triangles():
            if len(tri[0].face.verts)<4:
                continue
            for i,loop in enumerate(tri):
                a,b = loop.vert,tri[i-1].vert
                if a.index<b.index and not bm.edges.get((a,b)):
                    gain = square_strength(a)+square_strength(b)
                    if gain:
                        options.add((-gain,a.index,b.index))
        for _,x,y in sorted(options):
            yield 'junction',x,y
    if strips:
        yield from strip_diagonals(bm)
    for _,x,y in sorted(edges):
        yield 'merge',x,y
    for _,x,y in sorted(flips):
        yield 'rotate',x,y
    # Original tessellation diagonals are rechecked against the current face.
    for tri in bm.calc_loop_triangles():
        if len(tri[0].face.verts)>3:
            for i,l in enumerate(tri):
                a,b = l.vert,tri[i-1].vert
                if a.index<b.index and not bm.edges.get((a,b)):
                    yield 'split',a.index,b.index


def attempt(bm, op, x, y, limit, angle):
    a,b = bm.verts[x],bm.verts[y]
    edge = bm.edges.get((a,b))
    if op=='split':
        shared = set(a.link_faces)&set(b.link_faces)
        if edge or len(shared)!=1:
            return False
        f = shared.pop()
        if (warped(f) and len(f.verts)!=4) or not any(t[0].face==f and {a,b}<={l.vert for l in t}
                                for t in bm.calc_loop_triangles()):
            return False
        normal = f.normal.copy()
        other, _ = bmesh.utils.face_split(f,a,b)
        bm.normal_update()
        if any(h.normal.dot(normal)<.94 for h in (other,f)):
            return False
    else:
        if (not edge or not edge.is_manifold or not edge.is_contiguous or
                protected(edge) or edge.calc_face_angle()>angle):
            return False
        f,g = edge.link_faces
        verts = set(f.verts)|set(g.verts)
        if len(verts)!=len(f.verts)+len(g.verts)-2 or len(verts)>12:
            return False
        normal = (f.calc_area()*f.normal+g.calc_area()*g.normal).normalized()
        if op=='rotate':
            if len(verts)!=4:
                return False
            if not bmesh.ops.rotate_edges(bm,edges=[edge],use_ccw=False)['edges']:
                return False
            bm.normal_update()
            return all(h.normal.dot(normal)>.9 for h in bm.faces if set(h.verts)<=verts)
        center = sum((v.co for v in sorted(verts,key=lambda v:v.index)),Vector())/len(verts)
        panel = Plane.through(tuple(normal),tuple(center))
        moves = {}
        for v in verts:
            sides = [plane(h) for h in v.link_faces if h not in (f,g) and len(h.verts)>3]
            p = Vector(closest_intersection(v.co,[panel,*sides]))
            if (p-v.co).length>limit or (v.is_boundary and (p-v.co).length>1e-6):
                return False
            moves[v] = p
        old = {h:h.normal.copy() for v in verts for h in v.link_faces}
        for v,p in moves.items():
            v.co = p
        bm.normal_update()
        if any(h.normal.dot(n)<.94 for h,n in old.items()):
            return False
        bmesh.ops.dissolve_edges(bm,edges=[edge],use_verts=False)
    return True


def touchup(bm, settings):
    index_mesh(bm)
    emphasis = settings['concavity']/100
    groups = settings.get('groups',0)/100
    square = settings.get('square',0)/100
    strips = settings.get('strips',0)/100
    if not bm.faces or loss(features(bm),emphasis,strips,square,groups) < .0001:
        return Counter()
    unit = scale(bm)
    limit = unit*settings['travel']/100
    angle = radians(settings['bend'])
    start = [v.co.copy() for v in bm.verts]
    current = bm.copy()
    profile = features(bm)
    index_mesh(current)
    best = loss(profile,emphasis,strips,square,groups)
    maximum = contacts(bm)
    narrow = sum(len(f.verts)==3 and width(f)<.02*unit for f in bm.faces)
    bent = sum(warped(f) for f in bm.faces)
    accepted = Counter()
    try:
        # Bound total work on dense meshes. Keep vertex indices stable across copies.
        budget = min(350, max(8, 90000//max(1,len(bm.faces))))
        for i,(op,x,y) in enumerate(candidates(bm,angle,emphasis,strips,square,groups)):
            if i>=budget or sum(accepted.values())>=settings['budget']:
                break
            if op=='junction':
                if max(square_strength(current.verts[x]),square_strength(current.verts[y]))==0:
                    continue
                op='split'
            trial = current.copy()
            try:
                index_mesh(trial)
                if not attempt(trial,op,x,y,limit,angle):
                    continue
                index_mesh(trial)
                if len(trial.verts)!=len(start) or any((v.co-start[v.index]).length>limit+1e-6
                                                      for v in trial.verts):
                    continue
                candidate = features(trial)
                if groups>=1 and (candidate['crowded']>profile['crowded'] or
                                  candidate['largestGroup']>max(6,profile['largestGroup'])):
                    continue
                if square>=1 and candidate['square']>profile['square']:
                    continue
                if strips>=1 and (candidate['longest']>profile['longest'] or
                                  candidate['runs']>profile['runs']):
                    continue
                score = loss(candidate,emphasis,strips,square,groups)
                if score>=best-1e-7:
                    continue
                validate_patch(trial.edges,trial.faces,{},retained_warp=set(trial.faces))
                if any(not v.is_manifold for v in trial.verts):
                    continue
                thin = sum(len(f.verts)==3 and width(f)<.02*unit for f in trial.faces)
                warp = sum(warped(f) for f in trial.faces)
                if thin>narrow or warp>bent:
                    continue
                hits = contacts(trial)
                if hits>maximum:
                    continue
                profile = candidate
                best,maximum,narrow,bent = score,hits,thin,warp
                current,trial = trial,current
                accepted[op] += 1
            except (ValueError,RuntimeError):
                continue
            finally:
                trial.free()
        if accepted:
            replace_mesh(bm,current)
        return accepted
    finally:
        current.free()
