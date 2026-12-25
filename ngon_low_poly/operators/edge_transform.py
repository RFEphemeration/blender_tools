"""Transform a crease by moving its two supporting planes together."""
import bpy
import bmesh
from mathutils import Vector
from .face_rotate import RotationDrag
from .face_rotate_topology import RotationSession
from .face_translate import TranslationDrag
from .island_preview import IslandPreview
from .edge_grab import EdgeGrab
from ..geometry.constraints import fit, plane, rotation_limit
from ..geometry.planes import Plane, dot
from ..geometry.slide import clip_slide
from ..geometry.patch import rebuild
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


class EdgeSession(RotationSession):
    def flex_patch(self, moves):
        """Split only panels that would otherwise warp at a moved endpoint."""
        verts = list(self.verts)
        ids = {v: i for i, v in enumerate(verts)}
        points = [moves.get(v, v.co) for v in verts]
        loops = {i: [ids[v] for v in f.verts] for i, f in enumerate(self.faces)}
        overrides = {}
        for i, face in enumerate(self.faces):
            if not any(v in moves for v in face.verts):
                continue
            ring = loops[i]
            if len(ring) > 3:
                if self.triangles is None:
                    self.triangles = {}
                    for tri in self.bm.calc_loop_triangles():
                        if tri[0].face in self.planes:
                            self.triangles.setdefault(tri[0].face, []).append([loop.vert for loop in tri])
                # Keep the original face key on the part touching the
                # selected edge so selection and attributes follow it.
                parts = [[ids[v] for v in tri] for tri in sorted(
                    self.triangles[face], key=lambda tri: not moves.keys() <= set(tri))]
            else:
                parts = [ring]
            for part, triangle in enumerate(parts):
                a, b, c = (points[j] for j in triangle)
                normal = (b-a).cross(c-a)
                # A warped n-gon's existing triangles can face away from
                # its average normal. Test the actual change in orientation.
                x, y, z = (verts[j].co for j in triangle)
                if normal.dot((y-x).cross(z-x)) <= 0:
                    raise ValueError("Triangle flipped")
                support = Plane.through(normal, a)
                if not part and all(abs(dot(support.normal, points[j])-support.offset) < 1e-6
                                    for j in ring):
                    overrides[i] = support
                    break
                key = i if not part else (i, part)
                loops[key] = triangle
                overrides[key] = support
        return self.build(points, loops, overrides[0], overrides, local=True)

    def __init__(self, bm, edge):
        first, self.second = edge.link_faces
        super().__init__(bm, first)
        self.triangles = None
        self.second_index = self.faces.index(self.second)
        if self.solid:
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
            if min(gaps) < -1e-6 or max(gaps) <= 1e-6:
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
        if self.solid:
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
                points, faces = rebuild(self.faces, planes, planes[first], self.second)
        else:
            points, faces = rebuild(self.faces, planes, planes[first], self.second)
        return self.build_edge(points, faces, planes, limit)

    def build_edge(self, points, faces, planes, limit):
        first = self.faces[0]
        if len(set(faces.get(0, [])).intersection(faces.get(self.second_index, []))) != 2:
            raise ValueError("The selected edge disappeared")
        if limit and any(self.original.find(p)[2] > limit for p in points):
            raise ValueError("Rotation exceeds the corner travel limit")
        return self.build(points, faces, planes[first], {self.second_index: planes[self.second]})

    def select_result(self, faces):
        edge, = set(faces[0].edges).intersection(faces[self.second_index].edges)
        edge.select_set(True)
        self.bm.select_history.clear()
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
        self.limit = (max(rotation_limit(f) for f in self.edge.link_faces)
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
            try:
                self.session.show(self.generate_preview())
                self.session.finish()
            except Exception:
                self.session.restore()
                raise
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
    hint = "G: slide   X/Y/Z: local axis   D: bisector   P: toggle parallel   "
    parallel: bpy.props.BoolProperty(name="Keep Face Normals", default=False)
    direction: bpy.props.EnumProperty(name="Direction", items=[
        ('D', "Bisector", "Between adjacent face normals"),
        ('X', "Local X", ""), ('Y', "Local Y", ""), ('Z', "Local Z", "")])

    def begin_drag(self, context):
        self.setup_edge(self.bm)
        self.direction = 'D'
        self.units_per_pixel = self.edge.calc_length() / 200

    def handle_motion(self, event):
        if event.type == 'P' and event.value == 'PRESS':
            self.parallel = not self.parallel
            return True
        if event.type in {'X', 'Y', 'Z', 'D'} and event.value == 'PRESS':
            self.direction = event.type
            return True
        return TranslationDrag.handle_motion(self, event)

    def move_axis(self):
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
        if not self.session.closed:
            moves = self.direct_moves()
            if moves:
                return self.session.flex_patch(moves)
        targets = self.targets()
        try:
            return self.session.transform(targets, self.limit)
        except ValueError:
            if self.parallel:
                raise
            return self.session.flex_patch(self.endpoint_moves())

    def endpoint_moves(self):
        a, b = self.edge.verts
        tangent = (b.co - a.co).normalized()
        axis = self.move_axis()
        offset = axis - tangent * axis.dot(tangent)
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
