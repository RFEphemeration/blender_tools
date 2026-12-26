"""Adaptive face transforms using local corner fans or solid clipping."""
from itertools import combinations
from math import dist
import bpy
from mathutils import Vector
from mathutils.kdtree import KDTree
from .face_rotate import RotationDrag, FaceRotationDrag
from .face_translate import TranslationDrag
from ..geometry.slide import clip_slide
from .common import selected
from .island_preview import IslandSession, IslandPreview
from ..geometry.constraints import rotation_limit, local_face_moves
from ..geometry.patch import CornerFanError, rebuild
from ..geometry.planes import dot
from ..geometry.solid import ConvexSolid


class RotationSession(IslandSession):
    def __init__(self, bm, active):
        super().__init__(bm, active)
        self.limit = rotation_limit(active)
        self.original = KDTree(len(self.verts))
        for v in self.verts:
            self.original.insert(v.co, v.index)
        self.original.balance()
        # Only use whole-solid clipping when every plane supports the
        # entire island and each facet has a single source polygon.
        if (self.closed and all(dot(n, v.co) <= d + 1e-5
                                for n, d in self.planes.values() for v in self.verts)
                and all(e.calc_face_angle() > 1e-5 for e in self.edges)):
            # Only facets touching the removed plane can gain new neighbors.
            touching = {f for v in active.verts for f in v.link_faces if f != active}
            pairs = {tuple(sorted((f.index, g.index))) for f, g in self.edge_sources
                     if active not in (f, g)}
            pairs.update(tuple(sorted((f.index, g.index))) for f, g in combinations(touching, 2))
            by_index = {f.index: p for f, p in self.planes.items()}
            self.solid = ConvexSolid([self.planes[f] for f in self.faces[1:]],
                                     pairs=((by_index[i], by_index[j]) for i, j in sorted(pairs)))

    def translate(self, distance):
        active = self.faces[0]
        target = self.planes[active].translated(distance)
        return self.generate(target, distance=distance)

    def rebuild_translation(self, target, distance):
        active = self.faces[0]
        if self.closed and distance < 0 and all(
            dot(target.normal, e.other_vert(v).co) < self.planes[active].offset - 1e-6
            for v in active.verts for e in v.link_edges if e not in active.edges
        ):
            points, faces = clip_slide(self.faces, active.verts, target, 0)
        else:
            points, faces = (self.solid.cut(target) if self.solid else
                             rebuild(self.faces, self.planes, target))
        return self.build(points, faces, target)

    def generate(self, target, distance=None):
        try:
            if distance is not None:
                return self.rebuild_translation(target, distance)
            return self.rebuild_rotation(target)
        except ValueError as exc:
            active = self.faces[0]
            # A previous rotation can leave a fully planar but still
            # ambiguous fan of triangles around the same selected corner.
            twisted = any(f in self.warped for v in active.verts for f in v.link_faces)
            crowded = any(len(v.link_faces) > 3 for v in active.verts)
            if self.solid or not (twisted or crowded or isinstance(exc, CornerFanError)):
                raise
            normal = Vector(target.normal)
            if normal.dot(active.normal) <= 0:
                raise
            try:
                moves = local_face_moves(active, target, self.warped, self.limit)
                return self.flex_patch(moves)
            except ValueError:
                # Near-parallel supporting planes can send the corner far
                # beyond the next edge. Split only the newly bent panels
                # instead of insisting that those supports stay fixed.
                moves = {v: v.co + normal*(target.offset-normal.dot(v.co)) for v in active.verts}
                if any((point-v.co).length > self.limit for v, point in moves.items()):
                    raise
                try:
                    return self.flex_patch(moves)
                except ValueError:
                    collapse = {}
                    for v in active.verts:
                        for edge in v.link_edges:
                            other = edge.other_vert(v)
                            if (other not in moves and edge.is_manifold
                                    and edge.calc_length() < max(4e-6, self.limit*1e-6)):
                                collapse[other] = v
                    if not collapse:
                        raise
                    return self.flex_patch(moves, collapse)

    def rebuild_rotation(self, target):
        points, faces = (self.solid.cut(target) if self.solid else
                         rebuild(self.faces, self.planes, target))
        # A split creates corners without a one-to-one source. Measure
        # new corners from the closest original vertex on the moving face.
        moving = set(faces[0])
        for i, point in enumerate(points):
            travel = (min(dist(point, v.co) for v in self.faces[0].verts)
                      if i in moving else self.original.find(point)[2])
            if travel > self.limit:
                raise ValueError("Rotation exceeds the corner travel limit")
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
        self.result = None
        try:
            self.resolve_amount()
            if self.limited:
                if self.result:
                    self.session.delete(self.result[0])
                raise ValueError("Rotation exceeds the available travel")
            self.session.show(self.result)
            self.session.finish()
        except (ValueError, RuntimeError):
            self.session.restore()
            raise

    def begin_drag(self, context):
        self.session = RotationSession(self.bm, self.face)
        RotationDrag.begin_drag(self, context)

    def generate_preview(self):
        return self.session.generate(self.target(self.face))


class FaceTranslateTopology(IslandPreview, TranslationDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_translate_topology"
    bl_label = "Translate Face with Topology Changes"

    def apply_edit(self, bm):
        face, = selected(bm, 1)
        if self.distance:
            session = RotationSession(bm, face)
            try:
                session.show(session.translate(self.distance))
                session.finish()
            except Exception:
                session.restore()
                raise

    def begin_drag(self, context):
        self.session = RotationSession(self.bm, self.face)
        TranslationDrag.begin_drag(self, context)

    def generate_preview(self):
        return self.session.translate(self.distance)
