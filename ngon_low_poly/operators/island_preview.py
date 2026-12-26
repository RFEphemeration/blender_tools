"""Reversible display of a replacement mesh island."""
import bmesh
from mathutils.geometry import normal
from ..geometry.panels import partition, flat
from ..geometry.constraints import plane, warped
from ..geometry.intersections import closest_intersection
from ..geometry.planes import Plane, dot
from ..geometry.topology import validate_patch


def island(active):
    seen, stack = {active}, [active]
    while stack:
        for edge in stack.pop().edges:
            for face in edge.link_faces:
                if face not in seen:
                    seen.add(face)
                    stack.append(face)
    return [active] + sorted(seen - {active}, key=lambda f: f.index)


class IslandSession:
    active_index = 0

    def __init__(self, bm, active):
        self.bm = bm
        self.faces = island(active)
        self.verts = {v for f in self.faces for v in f.verts}
        self.edges = {e for f in self.faces for e in f.edges}
        if any(not v.is_manifold for v in self.verts):
            raise ValueError("Selected island has a disconnected vertex fan")
        if any(e.is_manifold and not e.is_contiguous for e in self.edges):
            raise ValueError("Inconsistent winding on the selected island")
        self.edge_sources = {frozenset(e.link_faces): e for e in self.edges if e.is_manifold}
        self.elements = [*self.verts, *self.edges, *self.faces]
        self.selected = [elem for elem in self.elements if elem.select]
        self.history = list(bm.select_history)
        self.old_active = bm.faces.active
        self.planes = {f: plane(f) for f in self.faces}
        self.warped = {f for f in self.faces if warped(f)}
        self.preview = []
        self.triangles = None
        self.solid = None
        self.closed = all(e.is_manifold for e in self.edges)

    def flex_patch(self, moves, collapse=None):
        """Split only panels that would otherwise warp at a moved endpoint."""
        collapse = collapse or {}
        verts = [v for v in self.verts if v not in collapse]
        ids = {v: i for i, v in enumerate(verts)}
        points = [moves.get(v, v.co) for v in verts]
        co = dict(zip(verts, points))
        for v, dest in collapse.items():
            ids[v] = ids[dest]
            co[v] = co[dest]
        moving = set(moves)
        moving.update(collapse)
        loops = {i: [ids[v] for v in f.verts] for i, f in enumerate(self.faces)}
        overrides = {}
        for i, face in enumerate(self.faces):
            if moving.isdisjoint(face.verts):
                continue
            ring = list(face.verts)
            if len(ring) > 3:
                if self.triangles is None:
                    self.triangles = {}
                    for tri in self.bm.calc_loop_triangles():
                        if tri[0].face in self.planes:
                            self.triangles.setdefault(tri[0].face, []).append([loop.vert for loop in tri])
                triangles = self.triangles[face]
            else:
                triangles = [ring]
            for tri in triangles:
                if len({ids[v] for v in tri}) < 3:
                    continue
                a, b, c = (co[v] for v in tri)
                x, y, z = (v.co for v in tri)
                if (b-a).cross(c-a).dot((y-x).cross(z-x)) <= 0:
                    raise ValueError("Triangle flipped")
            parts = partition(ring, triangles, co, moving, keep_stationary=face in self.warped)
            if any(v in collapse and collapse[v] in ring for v in ring):
                parts = [tri for tri in triangles if len({ids[v] for v in tri}) == 3]
                del loops[i]
            # Keep selection on the piece that owns the moved edge.
            parts.sort(key=lambda piece: not moving.issubset(piece))
            for part, piece in enumerate(parts):
                key = i if not part else (i, part)
                loops[key] = [ids[v] for v in piece]
                if moving.isdisjoint(piece) and not flat(piece, co):
                    overrides[key] = None  # pre-existing warped portion, copied in place
                else:
                    overrides[key] = Plane.through(normal([co[v] for v in piece]), co[piece[0]])
        return self.build(points, loops, overrides[0], overrides, local=True)

    def build(self, points, faces, target, overrides=None, *, local=False):
        supports = {}
        for i in faces:
            original = i[0] if isinstance(i, tuple) else i
            supports[i] = (target if original == self.active_index
                           else self.planes[self.source(original)])
        if overrides:
            supports.update(overrides)
        if self.warped and not local:
            # A clipped point on a twisted quad's boundary may miss the
            # original median plane. Reconcile all incident supports at once.
            constraints = [[] for _ in points]
            for i, ids in faces.items():
                for j in ids:
                    constraints[j].append(supports[i])
            points = [closest_intersection(p, planes) for p, planes in zip(points, constraints)]
        verts = []
        try:
            for point in points:
                verts.append(self.bm.verts.new(point))
            new = {}
            for idx, ids in faces.items():
                f = self.bm.faces.new([verts[i] for i in ids])
                f.normal_update()
                expected = supports[idx]
                if expected is not None and dot(f.normal, expected.normal) < 0.99999:
                    raise ValueError("Reversed face")
                new[idx] = f
            edges = {e for v in verts for e in v.link_edges}
            if any(not v.is_manifold for v in verts) or (self.closed and
                    any(not e.is_manifold for e in edges)):
                raise ValueError("Invalid corner fan")
            # A local endpoint edit copies all other polygons unchanged.
            # Don't project or reject unrelated pre-existing warped faces.
            changed = [new[k] for k, p in overrides.items() if p is not None] if local else new.values()
            validate_patch(edges, changed, {})
            return verts, new
        except Exception:
            self.delete(verts)
            raise

    def delete(self, verts):
        if verts:
            bmesh.ops.delete(self.bm, geom=list(verts), context='VERTS')

    def source(self, idx):
        return self.faces[idx]

    def show(self, result):
        self.delete(self.preview)
        self.preview = []
        if result is None:
            self.restore()
            return
        verts, faces = result
        self.preview = verts
        sources = {face: self.source(idx[0] if isinstance(idx, tuple) else idx)
                   for idx, face in faces.items()}
        for edge in {e for v in verts for e in v.link_edges}:
            src = self.edge_sources.get(frozenset(sources[f] for f in edge.link_faces))
            if src is not None:
                edge.seam, edge.smooth = src.seam, src.smooth
        for idx, face in faces.items():
            src = sources[face]
            face.material_index = src.material_index
            face.smooth = src.smooth
            face.copy_from_face_interp(src)
        for elem in self.elements:
            elem.select = False
            elem.hide = True
        self.select_result(faces)

    def select_result(self, faces):
        faces[self.active_index].select_set(True)
        self.bm.faces.active = faces[self.active_index]

    def restore(self):
        self.delete(self.preview)
        self.preview = []
        for elem in self.elements:
            elem.hide = False
        for elem in self.selected:
            elem.select = True
        self.bm.faces.active = self.old_active
        self.bm.select_history.clear()
        for elem in self.history:
            self.bm.select_history.add(elem)

    def finish(self):
        if self.preview:
            self.delete(self.verts)
            self.preview = []


class IslandPreview:
    def try_amount(self, value):
        if self.result is not None:
            self.session.delete(self.result[0])
        setattr(self, self.amount_property, value)
        self.result = None
        if not value:
            return True
        try:
            self.result = self.generate_preview()
            return True
        except (ValueError, RuntimeError):
            return False

    def preview(self, context):
        self.result = None
        self.resolve_amount()
        try:
            self.session.show(self.result)
        except Exception:
            self.cancel(context)
            raise
        self.result = None
        self.refresh(context)
        self.status(context)

    def restore(self):
        self.session.restore()

    def refresh(self, context):
        self.bm.normal_update()
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=True)
        context.area.tag_redraw()

    def confirm(self, context):
        self.session.finish()
        self.refresh(context)
