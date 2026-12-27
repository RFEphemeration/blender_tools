"""Screen-space edge slides with per-corner rail distances."""
from mathutils import Vector
from mathutils.geometry import intersect_line_line
from ..geometry.grab import rails, slide_position
from ..geometry.limits import CONTACT
from .gesture import SNAP_PIXELS


def components(edges):
    pending = set(edges)
    while pending:
        chain = set()
        stack = [min(pending, key=lambda e: e.index)]
        while stack:
            edge = stack.pop()
            if edge in pending:
                pending.remove(edge)
                chain.add(edge)
                for v in edge.verts:
                    stack.extend(e for e in v.link_edges if e in pending)
        yield chain


def screen_rails(view, edges, delta):
    """Prefer complete chains. A missing opposite side can still extend."""
    paths = {}
    for chain in components(edges):
        choices = []
        for side in (True, False):
            try:
                path = rails(chain, side)
            except ValueError:
                continue
            score = 0.
            for v, w in path.items():
                a, b = view.project(v.co), view.project(w.co)
                if a and b:
                    score += (b[0]-a[0]).normalized().dot(delta)
            choices.append((score,path))
        if not choices:
            raise ValueError("No continuous rail along this selection")
        paths.update(max(choices, key=lambda item:item[0])[1])
    return paths


def project_paths(view, paths, delta, extend):
    factors = {}
    for v,w in paths.items():
        start, end = view.project(v.co), view.project(w.co)
        t = 0.
        if start and end:
            ray = end[0]-start[0]
            if ray.length > 1:
                u = delta.dot(ray)/ray.length_squared
                # Convert projected fractions back to object-space distances.
                t = u*start[1]/max(.01*start[1], end[1]*(1-u)+u*start[1])
        factors[v] = max(-1. if extend else 0., min(.9999, t))
    return factors


def snap_paths(view, edges, paths, factors, cursor, extend):
    """Find true 3D intersections, including unequal extensions on a crease."""
    hits = []
    for e in edges:
        a,b = e.verts
        x,y = paths[a],paths[b]
        pair = intersect_line_line(a.co,x.co,b.co,y.co)
        if pair is None or (pair[0]-pair[1]).length > CONTACT:
            continue
        point = (pair[0]+pair[1])*.5
        screen = view.project(point)
        if not screen:
            continue
        ts = {}
        distances = [(screen[0]-cursor).length]
        for v in (a,b):
            ray = paths[v].co-v.co
            t = (point-v.co).dot(ray)/max(ray.length_squared,1e-20)
            if not (-1. if extend else 0.)-1e-6 <= t <= 1.000001:
                break
            ts[v] = max(-1., min(1.,t))
            projected = view.project(slide_position(v.co,paths[v].co,factors[v]))
            if projected and abs(factors[v]) > 1e-5:
                distances.append((projected[0]-screen[0]).length)
        else:
            if min(distances) <= SNAP_PIXELS:
                hits.append((min(distances),e.index,ts))
    if hits:
        factors.update(min(hits,key=lambda hit: hit[:2])[2])
        return True
    snapped = False
    for v,w in paths.items():
        a = view.project(slide_position(v.co,w.co,factors[v]))
        b = view.project(w.co)
        if a and b and factors[v] > .5 and (a[0]-b[0]).length <= SNAP_PIXELS:
            factors[v] = 1.
            snapped = True
    return snapped
