"""Transform a crease by moving its two supporting planes together."""
import bpy
import bmesh
from mathutils import Vector
from . import gesture
from .face_rotate import RotationDrag
from .face_translate import TranslationDrag
from .island_preview import IslandPreview, TransformSession
from .edge_grab import EdgeGrab
from .projection import DragView, cursor_offset
from ..geometry.constraints import fit, plane, rotation_limit
from ..geometry.limits import CONTACT
from ..geometry.patch import CornerFanError
from ..geometry.planes import Plane, dot
from ..geometry.strategies import solve_edge_move
from ..geometry.slide import clip_slide
from ..geometry.solid import ConvexSolid
from ..geometry.topology import commit


def selected_edge(bm, allow_flat=False):
    edges = [e for e in bm.edges if e.select]
    if len(edges) != 1 or sum(v.select for v in bm.verts) != 2:
        raise ValueError("Select exactly one edge")
    edge = edges[0]
    if not edge.is_manifold:
        raise ValueError("Select an edge joining two faces")
    if not allow_flat and edge.calc_face_angle() < 1e-5:
        raise ValueError("Select an edge joining two non-coplanar faces")
    return edge


class EdgeSession(TransformSession):
    def __init__(self, bm, edge):
        first, self.second = edge.link_faces
        super().__init__(bm, first)
        self.second_index = self.faces.index(self.second)
        if self.convex:
            from itertools import combinations
            nearby = {f for v in list(first.verts) + list(self.second.verts)
                      for f in v.link_faces if f != first}
            pairs = {frozenset(pair) for pair in combinations(nearby, 2)}
            pairs.update(pair for pair in self.edge_sources if first not in pair)
            pairs.update(frozenset((self.second, f)) for f in self.faces[1:]
                         if f != self.second)
            self.pairs = [tuple(pair) for pair in pairs]

    def sweep(self, targets):
        """Clip the connected material swept by each inward-moving face."""
        first = self.faces[0]
        for f, target in targets.items():
            gaps = [dot(target.normal, v.co) - target.offset for v in f.verts]
            if min(gaps) < -CONTACT or max(gaps) <= CONTACT:
                raise ValueError("Not an inward sweep")
        points, loops = clip_slide(self.faces, first.verts, targets[first], 0)
        # The second cut must see intersections created by the first.
        scratch = bmesh.new()
        try:
            verts = [scratch.verts.new(p) for p in points]
            keys = list(loops)
            if self.second_index not in keys:
                raise ValueError("The selected edge disappeared")
            faces = [scratch.faces.new([verts[i] for i in loops[k]]) for k in keys]
            scratch.normal_update()
            cap = keys.index(self.second_index)
            points, loops = clip_slide(faces, faces[cap].verts, targets[self.second], cap)
            if any(isinstance(k, tuple) for k in (*keys, *loops)):
                raise ValueError("Ambiguous edge across disconnected cut fragments")
            return points, {keys[i]: ring for i, ring in loops.items()}
        finally:
            scratch.free()

    def transform(self, targets, limit):
        first = self.faces[0]
        planes = {**self.planes, **targets}
        if self.convex:
            fixed = [planes[f] for f in self.faces[1:]]
            # Both planes move. Include every possible new neighbor of
            # the second plane when rebuilding the stationary lines.
            solid = ConvexSolid(fixed, pairs=((planes[a], planes[b]) for a, b in self.pairs))
            points, faces = solid.cut(planes[first])
        elif self.closed and limit is None and not self.warped:
            try:
                points, faces = self.sweep(targets)
                return self.build_edge(points, faces, planes, limit)
            except ValueError:
                points, faces = self.layout.rebuild(planes, planes[first], self.second)
        else:
            points, faces = self.layout.rebuild(planes, planes[first], self.second)
        return self.build_edge(points, faces, planes, limit)

    def build_edge(self, points, faces, planes, limit):
        first = self.faces[0]
        if limit:
            self.check_travel(points, limit)
        return self.build(points, faces, planes[first], {self.second_index: planes[self.second]})

    def stage(self, candidate):
        # Sharing two vertices is insufficient if they form a diagonal.
        a = candidate.loops.get(0, [])
        b = candidate.loops.get(self.second_index, [])
        reverse = set(zip(b[1:] + b[:1], b))
        shared = reverse.intersection(zip(a, a[1:] + a[:1]))
        if len(shared) != 1 or len(set(a).intersection(b)) != 2:
            raise ValueError("The selected edge disappeared")
        return super().stage(candidate)

    def select_result(self, faces):
        edge, = set(faces[0].edges).intersection(faces[self.second_index].edges)
        edge.select_set(True)
        self.bm.select_history.add(edge)
        self.bm.faces.active = faces[0]


class EdgeEdit:
    adaptive = False

    def reference_face(self, bm):
        self.edge = selected_edge(bm, self.amount_property == 'distance')
        return self.edge.link_faces[0]

    def moving_vertices(self):
        return {v for f in self.edge.link_faces for v in f.verts}

    def setup_edge(self, bm):
        self.edge = selected_edge(bm, self.amount_property == 'distance')
        self.limit = (rotation_limit(*self.edge.link_faces)
                      if self.amount_property == 'angle' else None)
        if self.adaptive:
            self.session = EdgeSession(bm, self.edge)

    def direct_moves(self):
        return None

    def fit_preview(self):
        moves = self.direct_moves()
        if moves:
            for v, co in moves.items():
                v.co = co
            return
        fit(self.targets(), max_travel=self.limit)

    def generate_preview(self):
        return self.session.transform(self.targets(), self.limit)

    def apply_edit(self, bm):
        self.setup_edge(bm)
        if not getattr(self, self.amount_property):
            return
        if self.adaptive:
            self.session.commit(self.generate_preview)
        elif moves := self.direct_moves():
            positions = {v.index: co for v, co in moves.items()}
            def apply_positions(mesh):
                for i, co in positions.items():
                    mesh.verts[i].co = co
            commit(bm, apply_positions)
        else:
            targets = {f.index: p for f, p in self.targets().items()}
            commit(bm, lambda m: fit({m.faces[i]: p for i, p in targets.items()},
                                     max_travel=self.limit))


class MoveDrag(EdgeGrab, EdgeEdit, TranslationDrag):
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}
    hint = "Alt: face plane   G: slide   X/Y/Z: local axis   D: bisector   P: toggle parallel   "
    parallel: bpy.props.BoolProperty(name="Keep Face Normals", default=False)
    direction: bpy.props.EnumProperty(name="Direction", items=[
        ('D', "Bisector", "Between adjacent face normals"),
        ('VIEW', "View", "Move toward the mouse"),
        ('X', "Local X", ""), ('Y', "Local Y", ""), ('Z', "Local Z", "")])

    def begin_drag(self, context):
        self.setup_edge(self.bm)
        self.direction = 'VIEW' if self.adaptive else 'D'
        self.offset = (0,0,0)
        self.delta = Vector((0,0))
        self.drag_context = context
        self.midpoint = sum((v.co for v in self.edge.verts), Vector()) / 2
        self.units_per_pixel = self.edge.calc_length() / 200
        self.capture_planes(context, self.edge.link_faces, self.midpoint)

    def pointer_sets_direction(self):
        return self.alt or self.direction == 'VIEW'

    def handle_motion(self, event):
        if event.type in {'LEFT_ALT', 'RIGHT_ALT'}:
            self.pick_plane(self.drag_context, event)
            if self.alt:
                self.previous_direction = self.direction
                self.direction = 'VIEW'
            else:
                self.direction = getattr(self, 'previous_direction', self.direction)
        elif self.alt and event.type in {'X', 'Y', 'Z', 'D'}:
            return False
        elif event.type == 'P' and gesture.pressed(event):
            self.parallel = not self.parallel
        elif event.type in {'X', 'Y', 'Z', 'D'} and gesture.pressed(event):
            self.direction = 'VIEW' if self.direction == event.type else event.type
        elif event.type == 'MOUSEMOVE':
            gesture.track_mouse(self, event)
        else:
            return False
        if self.alt:
            normal = self.planes[self.plane_index][1]
            try:
                offset = DragView(self.drag_context).plane_offset(self.midpoint, self.delta, normal)
            except ValueError as exc:
                self.error = str(exc)
                self.drag_context.area.header_text_set(self.error)
                return False
            self.offset = self.store_plane_offset(offset)
            self.distance = Vector(self.offset).length
        elif self.direction == 'D':
            self.distance = self.delta.x * self.units_per_pixel
        else:
            lock = None if self.direction == 'VIEW' else self.direction
            move = cursor_offset(self.drag_context, self.midpoint, self.delta, lock)
            self.offset = move
            self.distance = move.length if not lock else move['XYZ'.index(lock)]
        return True

    def move_axis(self):
        if self.direction == 'VIEW':
            return Vector(self.offset).normalized()
        a, b = self.edge.link_faces
        return ((a.normal + b.normal).normalized() if self.direction == 'D' else
                Vector(tuple(float(k == self.direction) for k in 'XYZ')))

    def direct_moves(self):
        # A triangle fan stays planar without imposing stationary planes
        # on the endpoints, even at high-valence vertices.
        if self.parallel or any(len(f.verts) != 3 for v in self.edge.verts for f in v.link_faces):
            return None
        return self.endpoint_moves()

    def generate_preview(self):
        return solve_edge_move(self)

    def endpoint_moves(self):
        a, b = self.edge.verts
        tangent = (b.co - a.co).normalized()
        axis = self.move_axis()
        offset = axis if self.adaptive else axis - tangent * axis.dot(tangent)
        if offset.length < 1e-6:
            raise ValueError("Direction is parallel to the edge")
        return {v: v.co + self.distance * offset for v in self.edge.verts}

    def targets(self):
        a, b = self.edge.link_faces
        axis = self.move_axis()
        if not self.parallel:
            start, end = (v.co for v in self.edge.verts)
            tangent = (end - start).normalized()
            if tangent.cross(axis).length < 1e-6:
                raise ValueError("Direction is parallel to the edge")
            point = start + self.distance * axis
            targets = {}
            for face in (a, b):
                # Hinge about a parallel line through the far side. For
                # triangles this fixes the tip, for rectangles the far edge.
                inward = face.normal.cross(tangent)
                far = max((v.co for v in face.verts if v not in self.edge.verts),
                          key=lambda p: abs(inward.dot(p - start)))
                width = inward.dot(far - start)
                if width * inward.dot(far - point) <= 0:
                    raise ValueError("Edge reached the opposite side of a face")
                normal = tangent.cross(far - point)
                targets[face] = Plane.through(normal if width > 0 else -normal, point)
            return targets
        if self.edge.calc_face_angle() < 1e-5:
            raise ValueError("Parallel move requires a crease")
        offsets = {f: axis.dot(f.normal) for f in (a, b)}
        if max(map(abs, offsets.values())) < 1e-6:
            raise ValueError("Direction is parallel to the edge")
        return {f: plane(f).translated(self.distance * d) for f, d in offsets.items()}

    def readout(self):
        if getattr(self, 'alt', False):
            return f"{self.plane_label()}   Edge offset {self.distance:+.5g}"
        mode = "parallel" if self.parallel else "hinge"
        return f"Edge offset {self.distance:+.5g} ({self.direction}, {mode})"


class EdgeRotationDrag(EdgeEdit, RotationDrag):
    use_center: bpy.props.BoolProperty(name="Pivot at Edge Midpoint", default=True)

    def begin_drag(self, context):
        self.setup_edge(self.bm)
        RotationDrag.begin_drag(self, context)
        world = context.edit_object.matrix_world
        view = context.region_data or context.space_data.region_3d
        self.to_local = (view.view_matrix @ world).to_3x3().inverted_safe()

    def drag_center(self):
        a, b = self.edge.verts
        return (a.co + b.co) / 2

    def tilt_vector(self):
        a, b = sorted(self.edge.verts, key=lambda v: v.index)
        return (self.original[b] - self.original[a]).normalized()

    def generate_preview(self):
        try:
            return super().generate_preview()
        except CornerFanError:
            # A crowded fan may not admit a unique pair of rotated support
            # planes. Rotate the actual endpoints and fit the incident patch.
            from mathutils import Matrix
            pivot = self.drag_center() if self.use_center else Vector(self.pivot)
            rotation = Matrix.Rotation(self.angle, 3, Vector(self.axis))
            moves = {v: pivot + rotation @ (v.co-pivot) for v in self.edge.verts}
            if any((p-v.co).length > self.limit for v,p in moves.items()):
                raise
            return self.session.flex_patch(moves)

    def targets(self):
        pivot = self.drag_center() if self.use_center else self.pivot
        return {f: plane(f).rotated(self.axis, pivot, self.angle) for f in self.edge.link_faces}


class EdgeMove(MoveDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_move_edge"
    bl_label = "Move Edge"


class EdgeRotate(EdgeRotationDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_rotate_edge"
    bl_label = "Rotate Edge"


class EdgeMoveTopology(IslandPreview, MoveDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_move_edge_topology"
    bl_label = "Move Edge with Topology Changes"
    adaptive = True


class EdgeRotateTopology(IslandPreview, EdgeRotationDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_rotate_edge_topology"
    bl_label = "Rotate Edge with Topology Changes"
    adaptive = True
