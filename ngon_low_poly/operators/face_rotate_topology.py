"""Adaptive face transforms using local corner fans or solid clipping."""
from itertools import combinations
from math import dist
import bpy
import bmesh
from .face_rotate import RotationDrag, FaceRotationDrag
from .face_translate import TranslationDrag
from ..geometry.contacts import rim_contacts
from ..geometry.strategies import solve_face
from ..geometry.slide import clip_slide
from .common import selected
from .island_preview import TransformSession, IslandPreview, SlideSnap
from ..geometry.constraints import rotation_limit
from ..geometry.limits import CONTACT
from ..geometry.planes import dot
from ..geometry.topology import validate_patch
from ..geometry.replacement import supported_replacement
from ..geometry.solid import ConvexSolid


class RotationSession(TransformSession):
    def __init__(self, bm, active):
        super().__init__(bm, active)
        self.limit = rotation_limit(active)
        self.solid = None
        if self.convex:
            # Only facets touching the removed plane can gain new neighbors.
            touching = {f for v in active.verts for f in v.link_faces if f != active}
            pairs = {tuple(sorted((f.index, g.index))) for f, g in self.edge_sources
                     if active not in (f, g)}
            pairs.update(tuple(sorted((f.index, g.index))) for f, g in combinations(touching, 2))
            by_index = {f.index: p for f, p in self.planes.items()}
            self.solid = ConvexSolid([self.planes[f] for f in self.faces[1:]],
                                     pairs=((by_index[i], by_index[j]) for i, j in sorted(pairs)))

    def build_layout(self, points, loops, target):
        # Only unchanged connectivity and stationary off-panel points can
        # reuse the displayed island. Rim flips can change either one.
        if self.warped or not self.layout.only_active_moved(points, loops):
            return self.build(points, loops, target)
        candidate = supported_replacement(points, loops, self.supports, {0: target},
                                          reconcile=False)
        layout = self.layout
        ring = layout.rings[0]
        reuse = self.coordinate_result is not None and self.coordinate_result[0] is self.preview
        if reuse:
            verts, faces = self.coordinate_result
            previous = [verts[i].co.copy() for i in ring]
            indices = {layout.face_ids[f] for v in self.faces[0].verts for f in v.link_faces}
        else:
            # A native copy keeps custom data on all four mesh domains.
            copy = bmesh.ops.duplicate(self.bm, geom=self.elements)
            # Returning from a split duplicates the hidden source island.
            if self.preview:
                for elem in copy['geom']:
                    elem.hide = False
            verts = [copy['vert_map'][v] for v in layout.ids]
            faces = {i: copy['face_map'][f] for i, f in enumerate(self.faces)}
            indices = faces.keys()
        try:
            for i in ring:
                verts[i].co = candidate.points[i]
            for i in indices:
                candidate.validate_face(i, faces[i])
            if reuse:
                # All remaining faces, supports and edge lengths were
                # validated on the first sample and have not changed.
                edges = {e for i in ring for e in verts[i].link_edges}
                validate_patch(edges, (faces[i] for i in indices), {})
            else:
                candidate.validate_surface(verts, faces, self.closed)
        except Exception:
            if reuse:
                for i, co in zip(ring, previous):
                    verts[i].co = co
                for i in indices:
                    faces[i].normal_update()
            else:
                self.delete(verts)
            raise
        self.coordinate_result = verts, faces
        return self.coordinate_result

    def translate(self, distance):
        active = self.faces[0]
        target = self.planes[active].translated(distance)
        return self.generate(target, distance=distance)

    def rebuild_translation(self, target, distance):
        active = self.faces[0]
        if self.closed and distance < 0 and all(
            dot(target.normal, e.other_vert(v).co) < self.planes[active].offset - CONTACT
            for v in active.verts for e in v.link_edges if e not in active.edges
        ):
            points, faces = clip_slide(self.faces, active.verts, target, 0)
        elif self.solid:
            points, faces = self.solid.cut(target)
        else:
            points, faces = self.layout.rebuild(self.planes, target)
            return self.build_layout(points, faces, target)
        return self.build(points, faces, target)

    def generate(self, target, distance=None):
        return solve_face(self, target, distance)

    def rebuild_rotation(self, target, *, alternate=None):
        points, faces = (self.solid.cut(target) if self.solid else
                         self.layout.rebuild(self.planes, target, alternate=alternate))
        # A split creates corners without a one-to-one source. Measure
        # new corners from the closest original vertex on the moving face.
        if 0 not in faces:
            raise ValueError("Rotation collapsed the selected face")
        moving = set(faces[0])
        for i, point in enumerate(points):
            travel = (min(dist(point, v.co) for v in self.faces[0].verts)
                      if i in moving else self.original.find(point)[2])
            if travel > self.limit:
                raise ValueError("Rotation exceeds the corner travel limit")
        if not self.solid:
            return self.build_layout(points, faces, target)
        return self.build(points, faces, target)


class FaceRotateTopology(IslandPreview, FaceRotationDrag, bpy.types.Operator):
    adaptive = True
    bl_idname = "mesh.ngon_rotate_topology"
    bl_label = "Rotate Face with Topology Changes"
    bl_description = "Tilt a face and rebuild corner intersections as the supporting planes change"

    def apply_edit(self, bm):
        face, = selected(bm, 1)
        if not self.angle:
            return
        self.bm, self.face = bm, face
        self.capture_geometry()
        self.session = RotationSession(bm, face)
        self.session.commit(self.exact_rotation)

    def exact_rotation(self):
        self.result = None
        self.resolve_amount()
        if self.limited:
            if self.result:
                self.session.delete(self.result[0])
            raise ValueError("Rotation exceeds the available travel")
        return self.result

    def begin_drag(self, context):
        self.session = RotationSession(self.bm, self.face)
        RotationDrag.begin_drag(self, context)

    def generate_preview(self):
        return self.session.generate(self.target(self.face))


class AdaptiveTranslationDrag(SlideSnap, IslandPreview, TranslationDrag):
    hint = "Move left/right   Ctrl: snap to vertex   "

    def apply_edit(self, bm):
        face, = selected(bm, 1)
        if self.distance:
            session = RotationSession(bm, face)
            session.commit(session.translate, self.distance)

    def begin_drag(self, context):
        self.session = RotationSession(self.bm, self.face)
        TranslationDrag.begin_drag(self, context)
        n, d = self.session.planes[self.face]
        solid = self.session.solid
        self.outward = solid.support_offset(n) - d if solid else float("inf")
        self.showing_limit = None
        self.contacts = [(dot(n, v.co)-d, v.co.copy()) for v in self.session.verts
                         if v not in self.face.verts]
        # The opposite end of a convex sweep is an original vertex, not
        # an extrapolated intersection of the moving rim's supports.
        self.inward = min((gap for gap, _ in self.contacts), default=0) if solid else 0
        self.contacts.extend((dot(n, p)-d, p) for p in rim_contacts(self.face, self.session.planes))

    def support_limit(self):
        if getattr(self, 'snap_requested', False):
            return None
        if self.outward > CONTACT and self.distance > self.outward + CONTACT:
            return self.outward - CONTACT
        if self.inward < -2 * CONTACT and self.distance < self.inward - CONTACT:
            # Clipping discards points within CONTACT of the cutting plane.
            return self.inward + 2 * CONTACT
        return None

    def preview(self, context):
        # Reuse only a validated, currently visible cap on the same side.
        limit = self.support_limit()
        if limit is not None and limit == self.showing_limit:
            self.distance = self.limit_distance
            self.limited, self.snapped, self.error = True, False, ""
            self.status(context)
            return
        self.showing_limit = None
        super().preview(context)
        if limit is not None and self.limited and self.distance * limit > 0 and not self.error:
            self.limit_distance = self.distance
            self.showing_limit = limit

    def resolve_amount(self):
        requested = self.distance
        limit = self.support_limit()
        if limit is not None:
            # Ill-conditioned slivers still use the validated bracket search.
            if self.try_amount(limit):
                self.limited, self.snapped, self.error = True, False, ""
                return
            self.distance = requested
        super().resolve_amount()

    def generate_preview(self):
        return self.session.translate(self.distance)


class FaceTranslateTopology(AdaptiveTranslationDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_translate_topology"
    bl_label = "Translate Face with Topology Changes"
