from math import atan, radians, degrees
from itertools import combinations
import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from . import gesture
from .interactive import FaceLocalFit, PlaneDrag
from .common import selected
from ..geometry.limits import contact_radius, last_valid, PLANAR
from ..geometry.planes import Plane
from ..geometry.constraints import affected_vertices, fit, plane, rotation_limit


class RotationDrag(PlaneDrag):
    travel_limit = staticmethod(rotation_limit)
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    angle: bpy.props.FloatProperty(name="Angle", default=0.1, subtype='ANGLE')
    axis: bpy.props.FloatVectorProperty(name="Local Axis", default=(1, 0, 0))
    use_center: bpy.props.BoolProperty(name="Pivot at Face Center", default=True)
    pivot: bpy.props.FloatVectorProperty(name="Local Pivot", subtype='XYZ')

    hint = "X/Y/Z: local axis   D: dynamic   "
    amount_property = "angle"

    def draw(self, context):
        self.layout.prop(self, "angle")
        self.layout.prop(self, "axis")
        self.layout.prop(self, "use_center")
        if not self.use_center:
            self.layout.prop(self, "pivot")

    def drag_center(self):
        return self.face.calc_center_median()

    def tilt_vector(self):
        return self.normals[self.face]

    def begin_drag(self, context):
        self.use_center = True
        self.axis_name = 'D'
        # Sidebar invocations have UI-region coordinates. Work in window
        # pixels so the same projection works from a panel, menu or shortcut.
        region = context.region
        if region.type != 'WINDOW':
            region = next(r for r in context.area.regions if r.type == 'WINDOW')
        view = context.region_data or context.space_data.region_3d
        world = context.edit_object.matrix_world
        center = world @ self.drag_center()
        point = location_3d_to_region_2d(region, view, center)
        if point is None or not (0 <= point.x < region.width and 0 <= point.y < region.height):
            raise ValueError("Bring the rotation center into view before rotating")
        self.origin = Vector((region.x + round(point.x), region.y + round(point.y)))
        # Normal directions transform by inverse transpose, so the reverse
        # map from view space to object space uses the transpose.
        self.to_local = (view.view_matrix @ world).to_3x3().transposed()
        self.tilt_mouse = self.origin.copy()
        self.last_x = int(self.origin.x)
        context.window.cursor_warp(self.last_x, int(self.origin.y))

    def pointer_sets_direction(self):
        return self.axis_name == 'D'

    def handle_motion(self, event):
        if event.type in {'X', 'Y', 'Z', 'D'} and gesture.pressed(event):
            self.axis_name = 'D' if self.axis_name == event.type else event.type
            self.tilt_mouse = Vector((event.mouse_x, event.mouse_y))
            self.last_x = event.mouse_x
            if self.axis_name != 'D':
                self.axis = tuple(float(k == self.axis_name) for k in "XYZ")
                self.pixels = degrees(self.angle) * 4
                return True
        elif event.type != 'MOUSEMOVE':
            return False

        # Shift changes the gain of subsequent motion, even across a
        # lock toggle. Scaling the entire radius makes the face jump.
        mouse = Vector((event.mouse_x, event.mouse_y))
        if event.shift:
            self.origin += (1 - gesture.FINE_GAIN) * (mouse - self.tilt_mouse)
        self.tilt_mouse = mouse
        if self.axis_name != 'D':
            # Keep the dynamic pointer in sync during precision axis drags.
            return PlaneDrag.handle_motion(self, event)
        delta = mouse - self.origin
        direction = self.to_local @ delta.to_3d()
        axis = self.tilt_vector().cross(direction)
        self.pixels = delta.length
        if axis.length <= 1e-6 * direction.length:
            self.pixels = 0.0
        else:
            self.axis = tuple(axis.normalized())
            # Near an edge-on view the projected drag can cross zero
            # in one pixel. Fade the tilt continuously through that line.
            t = min(1.0, 2.0 * axis.length / direction.length)
            self.pixels *= t * (2.0 - t)
        self.angle = atan(self.pixels / 220.0)
        return True

    def set_amount(self, pixels):
        self.angle = radians(pixels * 0.25)

    def readout(self):
        if self.axis_name == 'D':
            return f"Dynamic tilt {degrees(self.angle):.2f}°"
        return f"Rotate local {self.axis_name} {degrees(self.angle):+.2f}°"

class FaceRotationDrag(FaceLocalFit, RotationDrag):
    """Recompute the first contact from the input mesh on every drag."""
    adaptive = False

    def capture_geometry(self):
        super().capture_geometry()
        self.initial_center = self.face.calc_center_median()
        self.initial_plane = plane(self.face)
        self.initial_corners = [self.original[v] for v in self.face.verts]
        self.travel = self.travel_limit(self.face)
        self.anchor = None

    def drag_center(self):
        return self.initial_center

    def target(self, face):
        pivot = self.initial_center if self.use_center else self.pivot
        rotated = self.initial_plane.rotated(self.axis, pivot, self.angle)
        if self.anchor is not None:
            return Plane.through(rotated.normal, self.anchor)
        return rotated

    def readout(self):
        return RotationDrag.readout(self) + ("  (corner locked)" if self.anchor is not None else "")

    def fit_preview(self):
        if self.anchor is None or not self.locked:
            return super().fit_preview()
        # A locked corner already satisfies the supports. Solving it again
        # becomes ill-conditioned as the tilted plane approaches its rail.
        moving = affected_vertices(self.face.verts).difference(self.locked)
        fit({self.face: self.target(self.face)}, moving, max_travel=self.travel)
        for v, point in self.locked.items():
            v.co = point

    def contact(self):
        # A topology preview contains a separate, newly built active face.
        face = self.result[1][0] if self.adaptive and self.result else self.face
        tolerance = contact_radius(self.travel)
        contacts = []
        self.locked = {}
        for v in face.verts:
            travel = (min((v.co-p).length for p in self.initial_corners)
                      if self.adaptive else (v.co-self.original[v]).length)
            touching = any(e.calc_length() < tolerance for e in v.link_edges)
            # A single float angle step near vertical can move a corner
            # several times farther than the edge contact tolerance.
            if touching or travel >= self.travel - 4 * tolerance:
                contacts.append(v.co.copy())
                if not self.adaptive:
                    self.locked[v] = v.co.copy()
        # Three independent stationary planes already fix the corner.
        if not contacts and abs(self.angle) < 1e-3:
            for v in self.face.verts:
                normals = [self.normals[f] for f in v.link_faces if f != self.face]
                if any(abs(a.cross(b).dot(c)) > 1e-6 for a,b,c in combinations(normals, 3)):
                    contacts.append(self.original[v].copy())
        if not contacts:
            return None
        if len(contacts) > 1:
            # At a handoff, a whole edge can reach the limit at once.
            # Either endpoint defines the same pivot line when aligned.
            axis = Vector(self.axis).normalized()
            if any((p - contacts[0]).cross(axis).length > tolerance for p in contacts[1:]):
                return None
        return contacts[0]

    def resolve_amount(self):
        requested = self.angle
        self.anchor = None
        PlaneDrag.resolve_amount(self)
        if not self.limited or not self.use_center:
            return
        anchor = self.contact()
        if anchor is None:
            return
        first = self.angle
        if abs(first) > 1e-3 and min((anchor-p).length for p in self.initial_corners) < self.travel * .999:
            # Stay slightly inside the valid side so rounding a
            # nearly collapsed edge to Blender floats won't flip a face.
            # Rebuilt recessed rims need enough width for a stable
            # polygon normal after converting the corners to floats.
            if self.try_amount(first * (.9999 if self.adaptive else .999995)):
                face = self.result[1][0] if self.adaptive else self.face
                anchor = min(face.verts, key=lambda v: (v.co-anchor).length).co.copy()
                for v in self.locked:
                    self.locked[v] = v.co.copy()
        self.anchor = anchor

        def pinned(angle):
            if not self.try_amount(angle):
                return False
            face = self.result[1][0] if self.adaptive else self.face
            return any((v.co-anchor).length < max(PLANAR, contact_radius(self.travel))
                       for v in face.verts)

        if pinned(requested):
            self.limited = False
            self.error = ""
            return
        # Stop at the next constraint, never restart at zero around the
        # shifted pivot. That would change the original face's position.
        good = last_valid(requested, pinned, start=first, steps=20)
        if good == first or not pinned(good):
            self.anchor = None
            self.try_amount(first)
        else:
            self.error = ""

    def apply_edit(self, bm):
        # Numeric input and redo use exactly the same contact search.
        self.bm = bm
        self.face, = selected(bm, 1)
        self.capture_geometry()
        self.resolve_amount()
        if self.limited:
            self.restore()
            raise ValueError("Rotation exceeds the available travel")


class FaceRotate(FaceRotationDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_rotate"
    bl_label = "Rotate Face Plane"
