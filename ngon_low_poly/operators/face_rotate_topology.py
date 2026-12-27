"""Adaptive face transforms using local corner fans or solid clipping."""
from itertools import combinations
import bpy
import bmesh
from .face_rotate import RotationDrag, FaceRotationDrag, RegionRotation
from .face_translate import TranslationDrag
from .face_slide import FaceSlide
from ..geometry.contacts import rim_contacts, follow_rim_contact, split_rim
from ..geometry.patch import CornerLayout, trim_options
from ..geometry.strategies import solve_face, bridge_fit
from ..geometry.slide import clip_slide
from .common import selected
from .island_preview import TransformSession, IslandPreview, SlideSnap
from ..geometry.constraints import rotation_limit
from ..geometry.limits import CONTACT, PLANAR
from ..geometry.planes import Plane, add, scale, dot
from ..geometry.topology import validate_patch
from ..geometry.replacement import supported_replacement
from ..geometry.solid import ConvexSolid


class RotationSession(TransformSession):
    def __init__(self, bm, active, resolution='FIXED'):
        self.resolution = resolution
        super().__init__(bm, active)
        self.limit = rotation_limit(active)
        self.section_cache = {}
        # The trim retry rebuilds the entire island from its supporting planes.
        self.trim_safe = all(e.calc_length() >= PLANAR for e in self.edges)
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
            self.check_widths(faces, indices)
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

    def select_result(self, faces):
        super().select_result(faces)
        if self.method == 'Split rim' and (0, 1) in faces:
            faces[0, 1].select_set(True)

    used_shelf = False
    method = 'Fixed planes'

    def translate(self, distance, shelves=True, *, continue_contacts=True):
        self.used_shelf = False
        self.method = 'Fixed planes'
        active = self.faces[0]
        target = self.planes[active].translated(distance)
        if self.resolution not in {'AUTO', 'FIXED'}:
            return self.generate(target, distance=distance)
        if (not shelves and self.resolution == 'AUTO') or not self.closed or self.solid or self.warped or abs(distance) > self.limit:
            return self.generate(target, distance=distance)
        if self.resolution == 'FIXED' and distance > 0:
            for points, loops in split_rim(self.layout, self.supports, target):
                try:
                    self.check_travel(points, self.limit, set(loops[0]) | set(loops.get((0,1), ())))
                    result = self.build(points, loops, target)
                except ValueError:
                    continue
                self.method = 'Split rim'
                return result
        from ..geometry.shelf import retract, extend, local_shelves
        try:
            result = retract(self, distance)
            if result:
                self.method = 'Retract shelf'
                return result
        except ValueError:
            pass
        try:
            return self.rebuild_translation(target, distance)
        except ValueError as exc:
            failure = exc.with_traceback(None)
        try:
            return self.trim_neighbors(target)
        except ValueError:
            pass
        from ..geometry.junction import junctions
        for trial in junctions(self.layout, self.supports, target):
            try:
                self.check_travel(trial.points, self.limit, set(trial.loops[0]))
                self.method = 'Split junction'
                return self.stage(trial)
            except ValueError:
                continue
        if self.resolution == 'FIXED':
            try:
                return solve_face(self, target, distance, failure=failure)
            except ValueError:
                if not continue_contacts or abs(distance) < PLANAR:
                    raise
                if any(len(v.link_edges) > 3 for v in active.verts):
                    step = distance * .01
                else:
                    # Once a rim reaches a rail endpoint, subsequent contacts
                    # must use the new adjacency. Retry once just past it.
                    plane = self.planes[active]
                    fractions = [(dot(plane.normal, e.other_vert(v).co) - plane.offset) / distance
                                 for v in active.verts for e in v.link_edges if e not in active.edges]
                    first = min((t for t in fractions if PLANAR < t*abs(distance)), default=1.)
                    if first >= .95:
                        raise
                    step = distance * first * 1.05
                try:
                    return self.continue_translation(target, distance, step)
                except ValueError:
                    raise failure from None
        try:
            return bridge_fit(self, target)
        except ValueError:
            pass
        # Find the last section using only supported solutions. Do not
        # overwrite a displayed coordinate preview during the search.
        self.coordinate_result = None
        lo, hi = 0., distance
        sections = []
        # Keep one search path, never live BMesh handles. Exact depths are
        # relative to the unchanged start plane for this gesture.
        previous, self.section_cache = self.section_cache, {}
        for _ in range(12):
            mid = (lo + hi) / 2
            if not lo and not self.trim_safe:
                # Anchor the initial failed probes to a common binary grid.
                # Overlapping mouse requests then test the exact same planes.
                from math import copysign, frexp, ldexp
                mid = copysign(ldexp(.5, frexp(.75*abs(hi))[1]), hi)
            if mid in previous:
                sample = self.section_cache[mid] = previous[mid]
                if sample is None:
                    hi = mid
                else:
                    sections.append(sample)
                    lo = mid
                continue
            try:
                section_plane = self.planes[active].translated(mid)
                try:
                    verts, faces = self.rebuild_translation(section_plane, mid)
                except ValueError:
                    verts, faces = self.trim_neighbors(section_plane, continue_split=False)
            except ValueError:
                self.section_cache[mid] = None
                hi = mid
                continue
            ids = {v: i for i, v in enumerate(verts)}
            sections.append((mid, [v.co.copy() for v in verts],
                             {k: [ids[v] for v in f.verts] for k, f in faces.items()}))
            self.delete(verts)
            self.section_cache[mid] = sections[-1]
            lo = mid
        # A very thin shelf may fail the planarity test at float precision.
        # Retry nearby sections only, never jump back to the original rim.
        for depth, points, rings in reversed(sections):
            if abs(lo-depth) > .005 * abs(distance):
                break
            if abs(distance-depth) <= 1e-5:
                continue
            for candidate in local_shelves(points, rings, self.supports, distance-depth, target):
                try:
                    self.check_travel(candidate.points, self.limit, set(candidate.loops[0]))
                    result = self.stage(candidate)
                except ValueError:
                    continue
                self.used_shelf = True
                return result
            try:
                result = self.stage(extend(points, rings, self.supports, distance-depth, target))
                self.used_shelf = True
                return result
            except ValueError:
                continue
        return solve_face(self, target, distance, failure=failure)

    def continue_translation(self, target, distance, step):
        """Resolve the initial fan before crossing a second rim contact."""
        # Never replace or delete a displayed coordinate preview with a probe.
        self.coordinate_result = None
        verts, faces = self.translate(step, continue_contacts=False)
        try:
            if 0 not in faces or (len(verts) == len(self.verts) and
                                  len(faces[0].verts) == len(self.faces[0].verts)):
                raise ValueError("No new junction to continue through")
            continuation = RotationSession(self.bm, faces[0], 'FIXED')
            sources = {f: k for k, f in faces.items()}
            points, panels = continuation.translate(distance-step, continue_contacts=False)
            try:
                ids = {v: i for i, v in enumerate(points)}
                loops = {}
                for key, panel in panels.items():
                    if not isinstance(key, int):
                        raise ValueError("Ambiguous source at second contact")
                    loops[sources[continuation.faces[key]]] = [ids[v] for v in panel.verts]
                coords = [v.co.copy() for v in points]
                self.check_travel(coords, self.limit, set(loops[0]))
                return self.build(coords, loops, target)
            finally:
                continuation.delete(points)
        finally:
            self.delete(verts)

    def rebuild_translation(self, target, distance):
        active = self.faces[0]
        if self.closed and distance < 0 and all(
            dot(target.normal, e.other_vert(v).co) < self.planes[active].offset - CONTACT
            for v in active.verts for e in v.link_edges if e not in active.edges
        ):
            try:
                points, faces = clip_slide(self.faces, active.verts, target, 0, local_slide=True)
            except ValueError:
                if self.solid:
                    raise
            else:
                return self.build(points, faces, target)
        if self.solid:
            points, faces = self.solid.cut(target)
        else:
            points, faces = self.layout.rebuild(self.planes, target)
            try:
                return self.build_layout(points, faces, target)
            except ValueError:
                if len(points) != len(self.layout.points):
                    raise  # split children no longer have the original contact IDs
                for trial, loops in follow_rim_contact(points, faces, self.layout.rings, self.supports, target):
                    try:
                        self.check_travel(trial, self.limit, set(loops[0]))
                        return self.build(trial, loops, target)
                    except ValueError:
                        continue
                raise
        return self.build(points, faces, target)

    def generate(self, target, distance=None):
        self.method = 'Fixed planes'
        return solve_face(self, target, distance)

    def trim_neighbors(self, target, *, continue_split=True):
        # Fan reconstruction assumes distinct intersections can still be
        # resolved after a second edit on the rebuilt island.
        if not self.trim_safe:
            raise ValueError("Existing edge is below the plane fitting tolerance")
        self.method = 'Trim corner'
        trims = trim_options(self.faces[0], target, self.planes)
        if not trims:
            raise ValueError("No crowded corners to trim")
        try:
            return self.rebuild_rotation(target, trims=trims)
        except ValueError:
            if not continue_split or not any(len(v.link_faces) > 4 for v in trims):
                raise

        # Resolve the initial split before testing subsequent edge crossings.
        # Interpolate plane equations so corners on the pivot stay stationary.
        start = self.supports[0]
        n = add(scale(start.normal, .99), scale(target.normal, .01))
        inv = dot(n, n) ** -.5
        early = Plane(scale(n, inv), (.99*start.offset + .01*target.offset)*inv)
        verts, faces = self.trim_neighbors(early, continue_split=False)
        try:
            if set(faces) != set(range(len(self.faces))):
                raise ValueError("Initial split changed the supporting panels")
            layout = CornerLayout([faces[i] for i in range(len(faces))])
            planes = {faces[i]: p for i, p in enumerate(self.supports)}
            planes[faces[0]] = early
            points, loops = layout.rebuild(planes, target)
            if not loops.get(0):
                raise ValueError("Split lost the selected face")
            self.check_travel(points, self.limit, set(loops[0]))
            return self.build(points, loops, target)
        finally:
            self.delete(verts)

    def rebuild_rotation(self, target, *, alternate=(), trims=None):
        points, faces = (self.solid.cut(target) if self.solid else
                         self.layout.rebuild(self.planes, target, alternate=alternate, trims=trims))
        if 0 not in faces:
            raise ValueError("Rotation collapsed the selected face")
        self.check_travel(points, self.limit, set(faces[0]))
        if not self.solid:
            try:
                return self.build_layout(points, faces, target)
            except ValueError:
                if len(points) != len(self.layout.points):
                    raise  # split children no longer have the original contact IDs
                for trial, loops in follow_rim_contact(points, faces, self.layout.rings, self.supports, target):
                    try:
                        self.check_travel(trial, self.limit, set(loops[0]))
                        return self.build(trial, loops, target)
                    except ValueError:
                        continue
                raise
        return self.build(points, faces, target)


class FaceRotateTopology(RegionRotation, IslandPreview, FaceRotationDrag, bpy.types.Operator):
    adaptive = True
    bl_idname = "mesh.ngon_rotate_topology"
    bl_label = "Rotate Face with Topology Changes"
    bl_description = "Tilt a face and rebuild corner intersections as the supporting planes change"

    def apply_single(self, bm):
        face, = selected(bm, 1)
        if not self.angle:
            return
        self.bm, self.face = bm, face
        self.capture_geometry()
        self.session = RotationSession(bm, face, 'FIXED')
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
        if not self.group:
            self.session = RotationSession(self.bm, self.face, 'FIXED')
        RotationDrag.begin_drag(self, context)

    def generate_preview(self):
        return self.session.generate(self.target(self.face))


class AdaptiveTranslationDrag(FaceSlide, SlideSnap, IslandPreview, TranslationDrag):
    adaptive = True
    hint = "Drag along normal   Alt: adjacent edge or face   Ctrl: snap to vertex   "

    def apply_normal(self, bm):
        face, = selected(bm, 1)
        if self.distance:
            session = RotationSession(bm, face, 'FIXED')
            session.commit(session.translate, self.distance)

    def begin_drag(self, context):
        self.session = RotationSession(self.bm, self.face, 'FIXED')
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
        cached = getattr(self, 'slide_bracket', None)
        if (cached and not self.limited and self.distance*cached[1] > 0
                and abs(self.distance) > abs(cached[1])):
            self.slide_bracket = None

    def find_limit(self, requested):
        # The exact requested position has already failed, even if the
        # cursor jumped past the previous bracket. Never cache mesh handles.
        if (self.session.solid or self.number_text or getattr(self, 'snap_requested', False)
                or not getattr(self, 'units_per_pixel', 0)):
            return super().find_limit(requested)
        key = (self.session, requested > 0)
        cached = getattr(self, 'slide_bracket', None)
        if cached and cached[0] == key and abs(requested) >= abs(cached[2]):
            return cached[1]
        valid, invalid = 0., requested
        tolerance = min(PLANAR, .02*self.units_per_pixel)
        for _ in range(24):
            mid = (valid+invalid)*.5
            if self.try_amount(mid):
                valid = mid
            else:
                invalid = mid
            if valid and abs(invalid-valid) < tolerance:
                break
        if valid:
            self.slide_bracket = (key, valid, invalid)
        return valid

    def generate_preview(self):
        return self.session.translate(self.distance)


class FaceTranslateTopology(AdaptiveTranslationDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_translate_topology"
    bl_label = "Translate Face with Topology Changes"
