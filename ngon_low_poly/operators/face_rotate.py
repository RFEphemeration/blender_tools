from math import atan, radians, degrees
import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from .interactive import PlaneDrag
from ..geometry.constraints import plane, rotation_limit


class RotationDrag(PlaneDrag):
    travel_limit = staticmethod(rotation_limit)
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    angle: bpy.props.FloatProperty(name="Angle", default=0.1, subtype='ANGLE')
    axis: bpy.props.FloatVectorProperty(name="Local Axis", default=(1, 0, 0))
    use_center: bpy.props.BoolProperty(name="Pivot at Face Center", default=True)
    pivot: bpy.props.FloatVectorProperty(name="Local Pivot", subtype='XYZ')

    hint = "X/Y/Z: local axis   D: dynamic   "
    amount_property = "angle"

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
        self.last_x = int(self.origin.x)
        context.window.cursor_warp(self.last_x, int(self.origin.y))

    def handle_motion(self, event):
        if event.type in {'X', 'Y', 'Z', 'D'} and event.value == 'PRESS':
            self.axis_name = event.type
            self.last_x = event.mouse_x
            if self.axis_name != 'D':
                self.axis = tuple(float(k == self.axis_name) for k in "XYZ")
                self.pixels = degrees(self.angle) * 4
                return True
        elif self.axis_name != 'D':
            return PlaneDrag.handle_motion(self, event)
        elif event.type not in {'MOUSEMOVE', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            return False

        delta = Vector((event.mouse_x, event.mouse_y)) - self.origin
        direction = self.to_local @ delta.to_3d()
        axis = self.tilt_vector().cross(direction)
        self.pixels = delta.length * (0.1 if event.shift else 1.0)
        if axis.length <= 1e-6 * direction.length:
            self.pixels = 0.0
        else:
            self.axis = tuple(axis.normalized())
        self.angle = atan(self.pixels / 220.0)
        return True

    def set_amount(self, pixels):
        self.angle = radians(pixels * 0.25)

    def readout(self):
        if self.axis_name == 'D':
            return f"Dynamic tilt {degrees(self.angle):.2f}°"
        return f"Rotate local {self.axis_name} {degrees(self.angle):+.2f}°"

    def target(self, face):
        pivot = face.calc_center_median() if self.use_center else self.pivot
        return plane(face).rotated(self.axis, pivot, self.angle)


class FaceRotate(RotationDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_rotate"
    bl_label = "Rotate Face Plane"
