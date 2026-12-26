"""Reversible display of a replacement mesh island."""
import bmesh
from mathutils.kdtree import KDTree
from ..geometry.local_patch import LocalPatch
from ..geometry.limits import PLANAR
from ..geometry.planes import dot
from ..geometry.replacement import discard, source_index, supported_replacement
from ..geometry.constraints import plane, warped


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
        self.hidden = {elem for elem in self.elements if elem.hide}
        self.selected = [elem for elem in self.elements if elem.select]
        self.history = list(bm.select_history)
        self.old_active = bm.faces.active
        self.planes = {f: plane(f) for f in self.faces}
        self.warped = {f for f in self.faces if warped(f)}
        self.preview = []
        self.supports = [self.planes[f] for f in self.faces]
        self.closed = all(e.is_manifold for e in self.edges)

    def build(self, points, faces, target, overrides=None):
        targets = {self.active_index: target}
        if overrides:
            targets.update(overrides)
        candidate = supported_replacement(points, faces, self.supports, targets,
                                          reconcile=bool(self.warped))
        return self.stage(candidate)

    def stage(self, candidate):
        if self.active_index not in candidate.loops:
            raise ValueError("The selected face disappeared")
        return candidate.build(self.bm, closed=self.closed)

    def delete(self, verts):
        discard(self.bm, verts)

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
        sources = {face: self.source(source_index(idx))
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
        self.bm.select_history.clear()
        self.select_result(faces)

    def select_result(self, faces):
        faces[self.active_index].select_set(True)
        self.bm.faces.active = faces[self.active_index]

    def restore(self):
        self.delete(self.preview)
        self.preview = []
        for elem in self.elements:
            elem.hide = elem in self.hidden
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


class TransformSession(IslandSession):
    """Shared input for face and edge transforms, independent of cut tools."""

    def __init__(self, bm, active):
        super().__init__(bm, active)
        self.original = KDTree(len(self.verts))
        for v in self.verts:
            self.original.insert(v.co, v.index)
        self.original.balance()
        # Only use whole-solid clipping when every plane supports the
        # entire island and each facet has a single source polygon.
        self.convex = (
            self.closed and all(e.calc_face_angle() > 1e-5 for e in self.edges)
            and all(dot(n, v.co) <= d + PLANAR for n, d in self.planes.values() for v in self.verts)
        )
        self.patch = LocalPatch(bm, self.faces, self.verts, self.planes, self.warped)

    def flex_patch(self, moves, collapse=None):
        return self.stage(self.patch.propose(moves, collapse))


class SlideSnap:
    """Snap a moving plane to a vertex only if the actual cap reaches it."""

    def handle_motion(self, event):
        if event.type in {'LEFT_CTRL', 'RIGHT_CTRL'}:
            self.set_amount(self.pixels)
        elif not super().handle_motion(event):
            return False
        self.snap_requested = (event.value == 'PRESS' if event.type in {'LEFT_CTRL', 'RIGHT_CTRL'}
                               else getattr(event, 'ctrl', False))
        return True

    def resolve_amount(self):
        self.snapped = False
        requested = getattr(self, self.amount_property)
        if requested and getattr(self, 'snap_requested', False):
            candidates = ((abs(value-requested), value, point)
                          for value, point in self.contacts
                          if value * requested > 0 and abs(value-requested) <= 14*self.units_per_pixel)
            for _, value, point in sorted(candidates, key=lambda item: item[0])[:8]:
                if self.try_amount(value):
                    cap = self.result[1][self.session.active_index]
                    if any((v.co-point).length <= PLANAR for v in cap.verts):
                        self.snapped = True
                        self.error = ""
                        self.limited = False
                        return
            setattr(self, self.amount_property, requested)
        super().resolve_amount()

    def readout(self):
        return super().readout() + ("  (vertex snap)" if getattr(self, 'snapped', False) else "")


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
