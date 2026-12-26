"""Shared modal controls for plane edits."""
import bmesh
from . import gesture
from .common import MeshEdit, selected, check_mesh, change_plane
from ..geometry.constraints import affected_vertices, fit, warped, local_face_moves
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

    def travel_limit(self, face):
        return None

    def reference_face(self, bm):
        face, = selected(bm, 1)
        return face

    def moving_vertices(self):
        return self.face.verts

    def fit_preview(self):
        fit({self.face: self.target(self.face)}, max_travel=self.travel_limit(self.face))

    def apply_edit(self, bm):
        face, = selected(bm, 1)
        change_plane(bm, face, self.target(face), self.travel_limit(face))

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
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}

        self.capture_geometry()
        self.pixels = 0.0
        self.last_x = event.mouse_x
        self.error = ""
        self.limited = False
        try:
            self.begin_drag(context)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.set_amount(0.0)
        self.status(context)
        return {'RUNNING_MODAL'}

    def capture_geometry(self):
        self.original = {v: v.co.copy() for v in affected_vertices(self.moving_vertices())}
        self.edges = {e for v in self.original for e in v.link_edges}
        self.normals = {f: f.normal.copy() for v in self.original for f in v.link_faces}

    def status(self, context):
        label = self.error or self.readout() + ("  (limit)" if self.limited else "")
        context.area.header_text_set(
            f"{label}  |  {self.hint}{gesture.HINT}")

    def restore(self):
        for v, co in self.original.items():
            v.co = co
        for f in self.normals:
            f.normal_update()

    def refresh(self, context):
        self.bm.normal_update()
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=False)
        context.area.tag_redraw()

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
            valid, invalid = 0.0, requested
            for _ in range(24):
                probe = (valid + invalid) * 0.5
                if self.try_amount(probe):
                    valid = probe
                else:
                    invalid = probe
            self.try_amount(valid)
            if not valid:
                self.error = "No valid movement in this direction"

    def preview(self, context):
        self.resolve_amount()
        self.refresh(context)
        self.status(context)

    def cancel(self, context):
        if self.bm.is_valid and self.face.is_valid:
            self.restore()
            self.refresh(context)
        context.area.header_text_set(None)

    def modal(self, context, event):
        if event.type in gesture.CANCEL:
            self.cancel(context)
            return {'CANCELLED'}
        if self.handle_motion(event):
            self.preview(context)
        elif event.type in gesture.CONFIRM and gesture.pressed(event) and not self.error:
            if not getattr(self, self.amount_property):
                self.cancel(context)
                return {'CANCELLED'}
            self.confirm(context)
            context.area.header_text_set(None)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def confirm(self, context):
        pass

    def handle_motion(self, event):
        if event.type != 'MOUSEMOVE':
            return False
        self.pixels += (event.mouse_x-self.last_x) * gesture.gain(event)
        self.last_x = event.mouse_x
        self.set_amount(self.pixels)
        return True
