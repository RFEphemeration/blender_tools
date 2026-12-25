"""Transform a crease by moving its two supporting planes together."""
import bpy
from mathutils import Vector
from .face_rotate import RotationDrag
from .face_rotate_topology import RotationSession
from .face_translate import TranslationDrag
from .island_preview import IslandPreview
from ..geometry.constraints import fit, plane, rotation_limit
from ..geometry.patch import rebuild
from ..geometry.solid import ConvexSolid
from ..geometry.topology import commit


def selected_edge(bm):
    edges = [e for e in bm.edges if e.select]
    if len(edges) != 1 or sum(v.select for v in bm.verts) != 2:
        raise ValueError("Select exactly one edge")
    edge = edges[0]
    if not edge.is_manifold or edge.calc_face_angle() < 1e-5:
        raise ValueError("Select an edge joining two non-coplanar faces")
    return edge


class EdgeSession(RotationSession):
    def __init__(self, bm, edge):
        first, self.second = edge.link_faces
        super().__init__(bm, first)
        self.second_index = self.faces.index(self.second)
        if self.solid:
            from itertools import combinations
            nearby = {f for v in list(first.verts) + list(self.second.verts)
                      for f in v.link_faces if f != first}
            pairs = {frozenset(pair) for pair in combinations(nearby, 2)}
            pairs.update(pair for pair in self.edge_sources if first not in pair)
            self.pairs = [tuple(pair) for pair in pairs]

    def transform(self, targets, limit):
        first = self.faces[0]
        planes = {**self.planes, **targets}
        if self.solid:
            fixed = [planes[f] for f in self.faces[1:]]
            # Both planes move. Include every possible new neighbor of
            # the second plane when rebuilding the stationary lines.
            solid = ConvexSolid(fixed, pairs=((planes[a], planes[b]) for a, b in self.pairs))
            points, faces = solid.cut(planes[first])
        else:
            points, faces = rebuild(self.faces, planes, planes[first], self.second)
        if len(set(faces[0]).intersection(faces.get(self.second_index, []))) != 2:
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
        self.edge = selected_edge(bm)
        return self.edge.link_faces[0]

    def moving_vertices(self):
        return {v for f in self.edge.link_faces for v in f.verts}

    def setup_edge(self, bm):
        self.edge = selected_edge(bm)
        self.limit = (max(rotation_limit(f) for f in self.edge.link_faces)
                      if self.amount_property == 'angle' else None)
        if self.adaptive:
            self.session = EdgeSession(bm, self.edge)

    def fit_preview(self):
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
        else:
            targets = {f.index: p for f, p in self.targets().items()}
            commit(bm, lambda m: fit({m.faces[i]: p for i, p in targets.items()},
                                     max_travel=self.limit))


class MoveDrag(EdgeEdit, TranslationDrag):
    hint = "X/Y/Z: local axis   D: bisector   "
    direction: bpy.props.EnumProperty(name="Direction", items=[
        ('D', "Bisector", "Between adjacent face normals"),
        ('X', "Local X", ""), ('Y', "Local Y", ""), ('Z', "Local Z", "")])

    def begin_drag(self, context):
        self.setup_edge(self.bm)
        self.direction = 'D'
        self.units_per_pixel = self.edge.calc_length() / 200

    def handle_motion(self, event):
        if event.type in {'X', 'Y', 'Z', 'D'} and event.value == 'PRESS':
            self.direction = event.type
            return True
        return TranslationDrag.handle_motion(self, event)

    def targets(self):
        a, b = self.edge.link_faces
        axis = ((a.normal + b.normal).normalized() if self.direction == 'D' else
                Vector(tuple(float(k == self.direction) for k in 'XYZ')))
        offsets = {f: axis.dot(f.normal) for f in (a, b)}
        if max(map(abs, offsets.values())) < 1e-6:
            raise ValueError("Direction is parallel to the edge")
        return {f: plane(f).translated(self.distance * d) for f, d in offsets.items()}

    def readout(self):
        return f"Edge offset {self.distance:+.5g} ({self.direction})"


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
