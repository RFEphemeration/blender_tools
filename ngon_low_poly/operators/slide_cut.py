"""Slide a new plane through one vertex or edge along existing edges."""
import bpy
from itertools import combinations
from mathutils import Vector
from .interactive import PlaneDrag
from .island_preview import IslandPreview, IslandSession, SlideSnap
from ..geometry.planes import Plane
from ..geometry.slide import clip_slide
from ..geometry.intersections import closest_intersection


def separating_direction(rays, axis):
    """Find a direction with positive clearance to all outgoing rays."""
    directions = [(r - axis * r.dot(axis)).normalized() for r in rays]
    # At maximum angular clearance either one, two or three rays are tight.
    candidates = list(directions)
    candidates.extend((a + b).normalized() for a, b in combinations(directions, 2))
    if not axis.length:
        for a, b, c in combinations(directions, 3):
            n = (b-a).cross(c-a).normalized()
            candidates.extend((n, -n))

    def clearance(n):
        return min(n.dot(d) for d in directions)

    result = max(candidates, key=clearance)
    if clearance(result) < 1e-5:
        raise ValueError("No single cutting plane crosses all outgoing edges")
    return result


def feature(bm):
    verts = [v for v in bm.verts if v.select]
    if len(verts) == 1:
        item = verts[0]
    elif len(verts) == 2 and bm.edges.get(verts):
        item = bm.edges.get(verts)
    else:
        raise ValueError("Select one vertex or one edge")
    if any(not e.is_manifold for v in verts for e in v.link_edges):
        raise ValueError("The cut needs a closed neighborhood")
    return set(verts), list(item.link_faces)


class CutSession(IslandSession):
    active_index = -1

    def __init__(self, bm):
        self.removed, adjacent = feature(bm)
        super().__init__(bm, adjacent[0])
        self.normal = sum((f.normal for f in adjacent), Vector()).normalized()
        self.coords = {v: v.co for v in self.verts}
        for v in {v for f in self.warped for v in f.verts}:
            self.coords[v] = Vector(closest_intersection(v.co, [self.planes[f] for f in v.link_faces]))
        endpoints = [self.coords[v] for v in self.removed]
        self.origin = endpoints[0]
        rays = []
        for v in self.removed:
            for edge in v.link_edges:
                other = edge.other_vert(v)
                if other in self.removed:
                    continue
                rays.append(self.coords[other] - self.coords[v])
        spans = [r.dot(self.normal) for r in rays]
        if len(spans) < 3:
            raise ValueError("A cut needs at least three outgoing edges")
        self.taper = None
        if min(spans) <= 1e-6 and max(spans) >= -1e-6:
            axis = (endpoints[-1] - endpoints[0]).normalized()
            try:
                direction = separating_direction(rays, axis)
            except ValueError:
                if len(endpoints) != 2 or adjacent[0].normal.dot(adjacent[1].normal) > .999999:
                    raise
                # The edge cannot be truncated by one plane at both ends.
                # Leave both endpoints in place and taper back to them.
                self.taper = adjacent
                self.first_event = (endpoints[-1] - endpoints[0]).length * .1
                return
            self.normal = direction if direction.dot(self.normal) >= 0 else -direction
            spans = [r.dot(self.normal) for r in rays]
        self.sign = 1 if spans[0] > 0 else -1
        self.first_event = min(map(abs, spans))

    def source(self, idx):
        return self.faces[0] if idx < 0 else self.faces[idx]

    def tapered_cut(self, depth):
        """Inset the edge in both adjacent faces and close the two ends."""
        ids = {v: i for i, v in enumerate(self.verts)}
        points = [self.coords[v] for v in self.verts]
        faces = {i: [ids[v] for v in f.verts] for i, f in enumerate(self.faces)}
        offsets = []
        for face in self.taper:
            loop = next(l for l in face.loops if set(l.edge.verts) == self.removed)
            a, b = loop.vert, loop.link_loop_next.vert
            tangent = (self.coords[b] - self.coords[a]).normalized()
            inward = face.normal.cross(tangent).normalized()
            projection = self.normal.dot(inward)
            if abs(projection) < 1e-6:
                raise ValueError("No bevel direction on a flat edge")
            width = depth / abs(projection)
            start = len(points)
            for v, other, direction in (
                    (a, loop.link_loop_prev.vert, tangent),
                    (b, loop.link_loop_next.link_loop_next.vert, -tangent)):
                side = self.coords[other] - self.coords[v]
                height = side.dot(inward)
                slope = max(0, side.dot(direction) / height) if height > 1e-6 else 0
                points.append(self.coords[v] + width * (inward + direction * (1 + slope)))
            if (points[-1] - points[-2]).dot(tangent) < 1e-6:
                raise ValueError("Bevel ends meet")
            polygon = faces[self.faces.index(face)]
            pos = polygon.index(ids[a]) + 1
            polygon[pos:pos] = [start, start + 1]
            offsets.extend((start, start+1))
        p, q, r, s = offsets
        faces[-1] = [q, p, s, r]
        faces[-2] = [p, ids[b], s]
        faces[-3] = [q, r, ids[a]]
        ends = {}
        for i in (-2, -3):
            u, v, w = (points[j] for j in faces[i])
            ends[i] = Plane.through((v-u).cross(w-u), u)
        return self.build(points, faces, Plane.through(self.normal, points[p]), ends)

    def generate(self, depth):
        if depth <= 0:
            raise ValueError("Choose a positive depth")
        if self.taper:
            return self.tapered_cut(depth)
        target = Plane.through(self.normal, self.origin + self.normal * depth * self.sign)
        points, faces = clip_slide(self.faces, self.removed, target, self.active_index,
                                   self.sign, self.coords)
        return self.build(points, faces, target)


class SlideCut(SlideSnap, IslandPreview, PlaneDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_slide_cut"
    bl_label = "Cut and Slide Face"
    bl_description = "Turn one vertex or edge into a sliding planar bevel"
    depth: bpy.props.FloatProperty(name="Depth", min=0, default=0.1, subtype='DISTANCE')
    amount_property = "depth"
    hint = "Move right to cut   Ctrl: snap to vertex   "

    def reference_face(self, bm):
        return feature(bm)[1][0]

    def begin_drag(self, context):
        self.session = session = CutSession(self.bm)
        self.units_per_pixel = session.first_event / 250
        self.contacts = [] if session.taper else [
            ((point-session.origin).dot(session.normal)*session.sign, point.copy())
            for v, point in session.coords.items() if v not in session.removed]

    def set_amount(self, pixels):
        self.depth = max(0, pixels) * self.units_per_pixel

    def readout(self):
        return f"Cut depth {self.depth:.5g}" + ("  (vertex snap)" if getattr(self, "snapped", False) else "")

    def generate_preview(self):
        return self.session.generate(self.depth)

    def apply_edit(self, bm):
        session = CutSession(bm)
        if self.depth:
            try:
                session.show(session.generate(self.depth))
                session.finish()
            except Exception:
                session.restore()
                raise
