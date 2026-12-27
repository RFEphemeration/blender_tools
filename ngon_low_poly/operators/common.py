import bmesh
import bpy
from . import gesture
from .repair import offer_repair
from ..geometry.limits import last_valid
from ..geometry.topology import index_mesh
from ..geometry.transfer import replace_mesh


class MeshEdit:
    bl_options = {'REGISTER', 'UNDO'}
    planar_shortcut: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and len(context.objects_in_mode) == 1

    static_preview = False

    def prepare_preview(self, bm):
        pass

    def invoke(self, context, event):
        self.mesh = context.edit_object.data
        self.live = bmesh.from_edit_mesh(self.mesh)
        index_mesh(self.live)
        try:
            check_mesh(self.mesh, self.live)
            self.prepare_preview(self.live)
        except ValueError as exc:
            if not offer_repair(context, exc):
                self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        if (event.ctrl and not self.planar_shortcut) or context.area.type != 'VIEW_3D':
            return context.window_manager.invoke_props_dialog(self)
        self.snapshot = self.live.copy()
        index_mesh(self.snapshot)
        self.preview_valid = False
        self.preview_error = ""
        self.preview_changed = False
        if hasattr(self, 'distance'):
            self.number_text = ""
            self.requested_distance = 0.0
            self.last_x = event.mouse_x
            self.distance = 0
            self.drag_scale = max((e.calc_length() for e in self.live.edges
                                   if any(v.select for v in e.verts)), default=1) / 200
            self.update_preview(context)
            if self.static_preview and not self.preview_valid:
                self.report({'WARNING'}, self.preview_error)
                return self.finish_preview(context, False)
            context.window_manager.modal_handler_add(self)
            return {'RUNNING_MODAL'}
        self.update_preview(context)
        return self.preview_dialog(context)

    def preview_dialog(self, context):
        return context.window_manager.invoke_props_dialog(self, width=360)

    def preview_trial(self):
        trial = self.snapshot.copy()
        try:
            index_mesh(trial)
            self.apply_edit(trial)
            return trial
        except Exception:
            trial.free()
            raise

    def bounded_trial(self):
        # The retained trial is already validated. Do not replay an edit
        # on the live mesh while searching for the contact.
        best = None

        def accepts(value):
            nonlocal best
            self.distance = value
            try:
                trial = self.preview_trial()
            except (ValueError, RuntimeError):
                return False
            if best is not None:
                best.free()
            best = trial
            return True

        try:
            self.distance = last_valid(self.distance, accepts, steps=14)
            return best
        except Exception:
            if best is not None:
                best.free()
            raise

    def update_preview(self, context):
        self.preview_valid = False
        self.preview_error = ""
        drag = hasattr(self, 'distance')
        scalar = drag and not self.static_preview
        limited = False
        trial = None
        if scalar and gesture.incomplete(self.number_text):
            self.preview_error = "Enter a value"
        elif not scalar or self.distance:
            try:
                trial = self.preview_trial()
            except (ValueError, RuntimeError) as exc:
                if scalar:
                    trial = self.bounded_trial()
                    limited = trial is not None
                if trial is None:
                    self.preview_error = str(exc)
        if trial is not None:
            try:
                replace_mesh(self.live, trial)
                self.preview_changed = True
                self.preview_valid = not (limited and self.number_text)
                if not self.preview_valid:
                    self.preview_error = "Outside travel"
            finally:
                trial.free()
        elif self.preview_changed:
            replace_mesh(self.live, self.snapshot)
            self.preview_changed = False
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=True)
        if drag:
            if self.static_preview:
                label = "Merge to active vertex   " + gesture.CONFIRM_HINT
            elif self.number_text:
                label = gesture.number_header(self.number_text, f"Offset {self.distance:+.5g}",
                                              self.preview_error)
            else:
                label = gesture.drag_header(f"Offset {self.distance:+.5g}",
                                            error=self.preview_error, limited=limited)
            context.area.header_text_set(label)
        context.area.tag_redraw()

    def draw(self, context):
        for prop in self.properties.bl_rna.properties:
            if prop.identifier != 'rna_type' and not prop.is_hidden and not prop.is_readonly:
                self.layout.prop(self, prop.identifier)
        if getattr(self, 'preview_error', ''):
            self.layout.label(text=self.preview_error, icon='ERROR')
        elif getattr(self, 'summary', ''):
            self.layout.label(text=self.summary)

    def check(self, context):
        if getattr(self, 'snapshot', None) is not None:
            self.update_preview(context)
            return True
        return False

    def finish_preview(self, context, accept):
        if not accept and self.preview_changed and self.live.is_valid:
            replace_mesh(self.live, self.snapshot)
            bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=True)
        self.snapshot.free()
        self.snapshot = None
        if hasattr(self, 'distance'):
            context.area.header_text_set(None)
        return {'FINISHED'} if accept else {'CANCELLED'}

    def cancel(self, context):
        if getattr(self, 'snapshot', None) is not None:
            self.finish_preview(context, False)

    def modal(self, context, event):
        if event.type in gesture.CANCEL:
            return self.finish_preview(context, False)
        text = None if self.static_preview else gesture.edit_number(self.number_text, event)
        if text is not None:
            self.number_text = text
            self.distance = (self.requested_distance if not text else
                             0.0 if gesture.incomplete(text) else float(text))
            self.update_preview(context)
        elif event.type == 'MOUSEMOVE' and not self.static_preview:
            dx = event.mouse_x - self.last_x
            self.last_x = event.mouse_x
            self.requested_distance += dx * self.drag_scale * gesture.gain(event)
            if dx and not self.number_text:
                self.distance = self.requested_distance
                self.update_preview(context)
        elif gesture.pressed(event) and event.type in gesture.CONFIRM:
            if self.preview_valid:
                return self.finish_preview(context, True)
            if not self.preview_error:
                return self.finish_preview(context, False)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if getattr(self, 'snapshot', None) is not None:
            if not self.preview_valid:
                self.report({'WARNING'}, self.preview_error)
            return self.finish_preview(context, self.preview_valid)
        mesh = context.edit_object.data
        bm = bmesh.from_edit_mesh(mesh)
        index_mesh(bm)
        try:
            check_mesh(mesh, bm)
            self.apply_edit(bm)
        except (ValueError, RuntimeError) as exc:
            if not offer_repair(context, exc):
                self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        bmesh.update_edit_mesh(mesh, loop_triangles=True, destructive=True)
        return {'FINISHED'}


class ImmediateEdit(MeshEdit):
    """Use Blender's registered undo/redo operator for option changes."""

    def invoke(self, context, event):
        if event.ctrl and not self.planar_shortcut:
            return context.window_manager.invoke_props_dialog(self)
        return self.execute(context)


class RegionEdit(ImmediateEdit):
    """Merge and dissolve share their plane options and topology preference."""
    mode: bpy.props.EnumProperty(name="Normal", items=[
        ('ACTIVE', "Active Face", ""), ('AVERAGE', "Average", "Weight each face normal by its area")], default='AVERAGE')
    strict: bpy.props.BoolProperty(name="Lock Neighbor Normals", default=False,
        description="Keep neighboring planes fixed, including those of triangles and warped faces")

    def execute(self, context):
        self.adaptive = context.window_manager.ngon_adaptive
        return ImmediateEdit.execute(self, context)


def refresh_coordinates(context, mesh, bm, faces, vertices, *, replaced=False):
    """Refresh a coordinate-only edit, including normals of stationary neighbors."""
    # The native full pass is cheaper than many individual Python calls
    # once the affected patch represents a substantial part of the mesh.
    if len(vertices) * 8 > len(bm.verts):
        bm.normal_update()
    else:
        for face in faces:
            face.normal_update()
        for vertex in vertices:
            vertex.normal_update()
    bmesh.update_edit_mesh(mesh, loop_triangles=True, destructive=replaced)
    context.area.tag_redraw()


def check_mesh(mesh, bm):
    if mesh.shape_keys:
        raise ValueError("Shape keys are unsupported")
    if any(v.hide for v in bm.verts) or any(f.hide for f in bm.faces) or any(e.hide for e in bm.edges):
        seen = {v for v in bm.verts if v.select}
        stack = list(seen)
        while stack:
            v = stack.pop()
            if v.hide or any(e.hide for e in v.link_edges) or any(f.hide for f in v.link_faces):
                raise ValueError("Reveal hidden geometry on the selected island first")
            for edge in v.link_edges:
                other = edge.other_vert(v)
                if other not in seen:
                    seen.add(other)
                    stack.append(other)


def selected(bm, count):
    faces = [f for f in bm.faces if f.select]
    if len(faces) != count:
        raise ValueError(f"Select exactly {count} face(s)")
    return faces


def corner(bm, picked=-1):
    verts = [v for v in bm.verts if v.select]
    face = bm.faces.active
    panels = [f for f in bm.faces if f.select]
    if len(panels) == 1:
        face = panels[0]
    if face in panels:
        active = bm.select_history.active
        if active in verts and face in active.link_faces:
            return face.index, active.index
        if any(v.index == picked for v in face.verts):
            return face.index, picked
        raise ValueError("Press 1 for vertex mode, then click one corner of the active face without Shift")
    if len(verts) != 1:
        raise ValueError("Select one vertex on the active face")
    if face is None or face not in verts[0].link_faces:
        raise ValueError("Select a face first, then press 1 and click a vertex on that face")
    return face.index, verts[0].index
