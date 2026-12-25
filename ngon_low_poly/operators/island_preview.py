"""Reversible display of a replacement mesh island."""
import bmesh
from ..geometry.constraints import plane, warped
from ..geometry.intersections import closest_intersection
from ..geometry.planes import dot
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
        self.solid = None
        self.closed = all(e.is_manifold for e in self.edges)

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
                if dot(f.normal, expected.normal) < 0.99999:
                    raise ValueError("Reversed face")
                new[idx] = f
            edges = {e for v in verts for e in v.link_edges}
            if any(not v.is_manifold for v in verts) or (self.closed and
                    any(not e.is_manifold for e in edges)):
                raise ValueError("Invalid corner fan")
            # A local endpoint edit copies all other polygons unchanged.
            # Don't project or reject unrelated pre-existing warped faces.
            changed = [new[k] for k in overrides] if local else new.values()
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
