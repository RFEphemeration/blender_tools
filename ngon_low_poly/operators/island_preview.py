"""Reversible display of a replacement mesh island."""
from functools import cached_property
from math import dist
import bmesh
import bpy
from mathutils.kdtree import KDTree
from . import gesture
from .repair import IslandProblem
from ..geometry.topology import activate_face
from ..geometry.contacts import SlideContacts
from ..geometry.local_patch import LocalPatch
from ..geometry.patch import CornerLayout
from ..geometry.limits import PLANAR, check_width, panel_width
from ..geometry.solid import supports_island
from ..geometry.replacement import discard, source_index, supported_replacement
from ..geometry.constraints import plane, warped_supports, affected_vertices


def attribute_layers(elements):
    """Copy exposed value layers without replacing BMesh element handles."""
    layers = elements.layers
    return tuple(layer for kind in ('bool', 'int', 'float', 'float_vector',
                                    'color', 'float_color', 'string')
                 for layer in getattr(layers, kind).values()
                 if not layer.name.startswith(('.select_', '.hide_')))


def edge_positions(edge):
    return frozenset(tuple(v.co) for v in edge.verts)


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
    coordinate_result = None

    def __init__(self, bm, active):
        self.bm = bm
        self.faces = island(active)
        self.verts = {v for f in self.faces for v in f.verts}
        self.edges = {e for f in self.faces for e in f.edges}
        overloaded = [e for e in self.edges if len(e.link_faces) > 2]
        if overloaded:
            raise IslandProblem(active, f"{len(overloaded)} edges on this island have more than two faces. "
                             "Use Select Non-Manifold to locate them")
        if any(not v.is_manifold for v in self.verts):
            raise IslandProblem(active, "Selected island has a disconnected vertex fan")
        if any(e.is_manifold and not e.is_contiguous for e in self.edges):
            raise IslandProblem(active, "Inconsistent winding on the selected island")
        self.edge_sources = {}
        self.segment_sources = {}
        for edge in self.edges:
            pair = frozenset(edge.link_faces)
            if edge.is_manifold:
                if pair not in self.edge_sources:
                    self.edge_sources[pair] = edge
                    continue
                # A subdivided seam can share the same panels along several
                # segments. Never assign a sibling's data by iteration order.
                previous = self.edge_sources[pair]
                if previous is not None:
                    self.segment_sources[pair, edge_positions(previous)] = previous
                self.edge_sources[pair] = None
            self.segment_sources[pair, edge_positions(edge)] = edge
        self.edge_layers = attribute_layers(bm.edges)
        self.face_layers = attribute_layers(bm.faces)
        self.elements = [*self.verts, *self.edges, *self.faces]
        self.hidden = {elem for elem in self.elements if elem.hide}
        self.selected = [elem for elem in self.elements if elem.select]
        self.history = list(bm.select_history)
        self.old_active = bm.faces.active
        self.panel_fits = warped_supports(self.faces)
        self.warped = set(self.panel_fits)
        self.planes = {f: self.panel_fits[f].plane if f in self.warped else plane(f)
                       for f in self.faces}
        self.preview = []
        self.supports = [self.planes[f] for f in self.faces]
        self.closed = all(e.is_manifold for e in self.edges)

    def build(self, points, faces, target, overrides=None):
        targets = {self.active_index: target}
        if overrides:
            targets.update(overrides)
        # A fixed-plane edit should never refit distant warped surfaces.
        affected = None
        if self.warped and getattr(self, 'resolution', None) == 'FIXED':
            if not hasattr(self, 'affected_panels'):
                nearby = affected_vertices(v for i in targets for v in self.faces[i].verts)
                self.affected_panels = {self.layout.face_ids[f] for f in self.warped
                                        if any(v in nearby for v in f.verts)}
            affected = self.affected_panels
        candidate = supported_replacement(points, faces, self.supports, targets,
                                          reconcile=bool(self.warped), affected=affected)
        if affected is not None:
            for f in self.warped:
                i = self.layout.face_ids[f]
                if i in affected or i not in faces:
                    continue
                if (tuple(faces[i]) == self.layout.rings[i] and
                        all(tuple(points[j]) == self.layout.points[j] for j in faces[i])):
                    candidate.check_faces.discard(i)
        return self.stage(candidate)

    def stage(self, candidate):
        if self.active_index not in candidate.loops:
            raise ValueError("The selected face disappeared")
        return candidate.build(self.bm, closed=self.closed)

    def delete(self, verts):
        if self.coordinate_result is not None and verts is self.coordinate_result[0]:
            self.coordinate_result = None
        discard(self.bm, verts)

    def source(self, idx):
        return self.faces[idx]

    def show(self, result):
        if result is not None and result[0] is self.preview:
            return

        self.delete(self.preview)
        self.preview = []
        if result is None:
            self.restore()
            return
        verts, faces = result
        self.preview = verts
        if result is not self.coordinate_result:
            self.transfer_attributes(verts, faces)
        for elem in self.elements:
            elem.select = False
            elem.hide = True
        self.bm.select_history.clear()
        self.select_result(faces)

    def transfer_attributes(self, verts, faces):
        sources = {face: self.source(source_index(idx))
                   for idx, face in faces.items()}
        for edge in {e for v in verts for e in v.link_edges}:
            pair = frozenset(sources[f] for f in edge.link_faces)
            src = self.edge_sources.get(pair)
            if src is None and self.segment_sources and len(pair) == len(edge.link_faces):
                src = self.segment_sources.get((pair, edge_positions(edge)))
            if src is not None:
                for layer in self.edge_layers:
                    edge[layer] = src[layer]
                edge.seam, edge.smooth = src.seam, src.smooth
        for idx, face in faces.items():
            src = sources[face]
            for layer in self.face_layers:
                face[layer] = src[layer]
            face.material_index = src.material_index
            face.smooth = src.smooth
            face.copy_from_face_interp(src)

    def select_result(self, faces):
        active = faces[self.active_index]
        active.select_set(True)
        self.bm.faces.active = active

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

    def commit(self, generate, *args):
        """Run numeric execution and redo through the preview transaction."""
        try:
            self.show(generate(*args))
            self.finish()
        except Exception:
            self.restore()
            raise

    def finish(self):
        if self.preview:
            self.coordinate_result = None
            self.delete(self.verts)
            self.preview = []
            active = self.bm.faces.active
            if active is not None and active.select and self.bm.select_history.active is None:
                activate_face(self.bm, active)


class TransformSession(IslandSession):
    """Shared input for face and edge transforms, independent of cut tools."""

    def __init__(self, bm, active):
        super().__init__(bm, active)
        self.minimum = getattr(bpy.context.window_manager, "ngon_min_width", 0.)
        self.widths = [panel_width(f) for f in self.faces] if self.minimum else []
        # Only use whole-solid clipping when every plane supports the
        # entire island and each facet has a single source polygon.
        self.convex = (
            self.closed and all(e.calc_face_angle() > 1e-5 for e in self.edges)
            and supports_island(self.supports, self.verts, PLANAR)
        )

    def check_widths(self, faces, keys):
        if self.minimum:
            for key in keys:
                previous = self.widths[key] if isinstance(key, int) and key >= 0 else None
                check_width(faces[key], self.minimum, previous)

    def stage(self, candidate):
        candidate.absorb_slivers(self.minimum)
        verts, faces = super().stage(candidate)
        try:
            self.check_widths(faces, faces)
        except ValueError:
            self.delete(verts)
            raise
        return verts, faces

    @cached_property
    def original(self):
        tree = KDTree(len(self.verts))
        for i, v in enumerate(self.verts):
            tree.insert(v.co, i)
        tree.balance()
        return tree

    def check_travel(self, points, limit, moving=()):
        """Check new and displaced corners against their original supports."""
        stationary = () if self.convex else self.layout.points
        for i, point in enumerate(points):
            if i in moving:
                # A split cap can acquire a vertex from outside the old rim.
                travel = min(dist(point, v.co) for v in self.faces[0].verts)
            elif i < len(stationary) and point is stationary[i]:
                continue  # Original immutable tuple, hence exactly zero travel.
            else:
                travel = self.original.find(point)[2]
            if travel > limit:
                raise ValueError("Rotation exceeds the corner travel limit")

    @cached_property
    def layout(self):
        return CornerLayout(self.faces)

    @cached_property
    def patch(self):
        return LocalPatch(self.bm, self.layout, self.planes, self.warped)

    def flex_patch(self, moves, collapse=None):
        return self.stage(self.patch.propose(moves, collapse))


class SlideSnap:
    """Snap a moving plane to a vertex only if the actual cap reaches it."""

    def handle_motion(self, event):
        if event.type in gesture.CONTROLS:
            self.set_amount(self.pixels)
        elif not super().handle_motion(event):
            if (event.type != 'MOUSEMOVE' or
                    gesture.snap_held(event) == getattr(self, 'snap_requested', False)):
                return False
            self.set_amount(self.pixels)
        self.snap_requested = gesture.snap_held(event)
        return True

    def resolve_amount(self):
        self.snapped = False
        requested = getattr(self, self.amount_property)
        if requested and getattr(self, 'snap_requested', False):
            if not isinstance(self.contacts, SlideContacts):
                self.contacts = SlideContacts(self.contacts)
            radius = gesture.SNAP_PIXELS * self.units_per_pixel
            for value, points in self.contacts.nearby(requested, radius):
                if self.try_amount(value):
                    cap = self.result[1][self.session.active_index]
                    if any((v.co-p).length <= PLANAR for v in cap.verts for p in points):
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
        if self.result is not None and self.result[0] is not self.session.preview:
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
