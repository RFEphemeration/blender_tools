"""Shared modal controls for plane edits."""
from math import radians
import bmesh
from . import gesture
from .repair import offer_repair
from .common import MeshEdit, selected, check_mesh, refresh_coordinates
from ..geometry.constraints import affected_vertices, fit, warped, local_face_moves
from ..geometry.limits import last_valid
from ..geometry.topology import index_mesh, validate_patch


class FaceLocalFit:
    """A local alternative when the original neighboring planes conflict."""
    def capture_geometry(self):
        super().capture_geometry()
        self.twisted = {f for v in self.face.verts for f in v.link_faces
                        if f != self.face and warped(f)}

    def try_amount(self, value):
        if super().try_amount(value):
            return True
        if not self.twisted and sum(len(v.link_faces) > 3 for v in self.face.verts) < 2:
            return False
        self.restore()
        try:
            moves = local_face_moves(self.face, self.target(self.face), self.twisted,
                                     self.travel_limit(self.face))
            for v, co in moves.items():
                v.co = co
            touched = {f for v in moves for f in v.link_faces}
            for f in touched:
                f.normal_update()
            validate_patch(self.edges, touched, self.normals,
                           {f.index for f in touched - self.twisted})
            return True
        except ValueError:
            return False


class PlaneDrag(MeshEdit):
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING', 'GRAB_CURSOR_X'}

    number_text = ""

    def travel_limit(self, face):
        return None

    def reference_face(self, bm):
        face, = selected(bm, 1)
        return face

    def moving_vertices(self):
        return self.face.verts

    def fit_preview(self):
        fit({self.face: self.target(self.face)}, max_travel=self.travel_limit(self.face))

    def invoke(self, context, event):
        if context.area.type != 'VIEW_3D' or (event.ctrl and not self.planar_shortcut):
            return context.window_manager.invoke_props_dialog(self)
        result = self.start_plane_drag(context, event)
        if result == {'RUNNING_MODAL'}:
            context.window_manager.modal_handler_add(self)
        return result

    def start_plane_drag(self, context, event):
        self.mesh = context.edit_object.data
        self.bm = bmesh.from_edit_mesh(self.mesh)
        index_mesh(self.bm)
        try:
            check_mesh(self.mesh, self.bm)
            self.face = self.reference_face(self.bm)
        except ValueError as exc:
            if not offer_repair(context, exc):
                self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}

        self.capture_geometry()
        self.number_text = ""
        self.pixels = 0.0
        self.last_x = event.mouse_x
        self.error = ""
        self.limited = False
        try:
            self.begin_drag(context)
        except ValueError as exc:
            if not offer_repair(context, exc):
                self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.set_amount(0.0)
        self.mouse_amount = 0.0
        self.status(context)
        return {'RUNNING_MODAL'}

    def capture_geometry(self):
        self.original = {v: v.co.copy() for v in affected_vertices(self.moving_vertices())}
        self.edges = {e for v in self.original for e in v.link_edges}
        self.normals = {f: f.normal.copy() for v in self.original for f in v.link_faces}
        self.normal_vertices = {v for f in self.normals for v in f.verts}

    def status(self, context):
        if self.number_text:
            unit = " deg" if self.amount_property == 'angle' else ""
            problem = self.error or ("Outside travel" if self.limited else "")
            context.area.header_text_set(gesture.number_header(
                self.number_text, self.readout(), problem, unit))
            return
        context.area.header_text_set(gesture.drag_header(
            self.readout(), controls=self.hint, error=self.error, limited=self.limited))

    def restore(self):
        for v, co in self.original.items():
            v.co = co
        for f in self.normals:
            f.normal_update()

    def refresh(self, context):
        refresh_coordinates(context, self.mesh, self.bm, self.normals, self.normal_vertices)

    def try_amount(self, value):
        self.restore()
        setattr(self, self.amount_property, value)
        if not value:
            return True
        try:
            self.fit_preview()
            for f in self.normals:
                f.normal_update()
            validate_patch(self.edges, self.normals, self.normals)
            return True
        except (ValueError, RuntimeError):
            return False

    def resolve_amount(self):
        # Keep the raw mouse request separate from the accepted redo value.
        # All probes use the original planes and the current drag axis.
        requested = getattr(self, self.amount_property)
        self.limited = not self.try_amount(requested)
        self.error = ""
        if self.limited:
            valid = self.find_limit(requested)
            self.try_amount(valid)
            if not valid:
                self.error = "No valid movement in this direction"

    def find_limit(self, requested):
        return last_valid(requested, self.try_amount)

    def preview(self, context):
        self.resolve_amount()
        self.refresh(context)
        self.status(context)

    def cancel(self, context):
        if self.bm.is_valid and self.face.is_valid:
            self.restore()
            self.refresh(context)
        context.area.header_text_set(None)

    def preview_number(self, context):
        text = self.number_text
        if gesture.incomplete(text):
            self.error = "Enter a value"
        elif self.amount_property == 'depth' and float(text) < 0:
            self.error = "Use a positive depth"
        elif self.amount_property == 'angle' and self.axis_name == 'D' and not self.pixels:
            self.error = "Choose X, Y or Z, or drag to set the tilt"
        elif getattr(self, 'direction', None) == 'VIEW' and not any(self.offset):
            self.error = "Choose an axis or drag to set the direction"
        else:
            self.snap_requested = False
            value = float(text)
            if self.amount_property == 'angle':
                value = radians(value)
            setattr(self, self.amount_property, value)
            self.preview(context)
            return
        self.status(context)

    def pointer_sets_direction(self):
        return False

    def preview_motion(self, context, event):
        if not self.number_text:
            if not self.handle_motion(event):
                return False
            # Keep the request before snapping or clamping for Backspace.
            self.mouse_amount = getattr(self, self.amount_property)
            self.preview(context)
            return True

        # Keep the underlying mouse drag current for Backspace. A typed
        # amount on a fixed axis needs no geometry work as the cursor moves.
        accepted = getattr(self, self.amount_property)
        setattr(self, self.amount_property, self.mouse_amount)
        changed = self.handle_motion(event)
        self.mouse_amount = getattr(self, self.amount_property)
        setattr(self, self.amount_property, accepted)
        if changed and (event.type != 'MOUSEMOVE' or self.pointer_sets_direction()):
            self.preview_number(context)
        return changed

    def modal(self, context, event):
        if event.type in gesture.CANCEL:
            self.cancel(context)
            return {'CANCELLED'}
        text = gesture.edit_number(self.number_text, event)
        if text is not None:
            self.number_text = text
            if text:
                self.preview_number(context)
            else:
                self.snap_requested = gesture.snap_held(event)
                setattr(self, self.amount_property, self.mouse_amount)
                self.preview(context)
        elif self.number_text and event.type in gesture.CONTROLS:
            return {'RUNNING_MODAL'}
        elif self.preview_motion(context, event):
            return {'RUNNING_MODAL'}
        elif (event.type in gesture.CONFIRM and gesture.pressed(event) and not self.error
              and not (self.number_text and self.limited)):
            if not getattr(self, self.amount_property):
                self.cancel(context)
                return {'CANCELLED'}
            if self.confirm(context) is False:
                return {'RUNNING_MODAL'}
            context.area.header_text_set(None)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def confirm(self, context):
        pass

    def handle_motion(self, event):
        if event.type != 'MOUSEMOVE':
            return False
        if event.mouse_x == self.last_x:
            return False
        self.pixels += (event.mouse_x-self.last_x) * gesture.gain(event)
        self.last_x = event.mouse_x
        self.set_amount(self.pixels)
        return True
