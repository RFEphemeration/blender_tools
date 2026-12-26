import bmesh
import bpy
from . import gesture
from ..geometry.limits import last_valid
from ..geometry.topology import commit, index_mesh
from ..geometry.transfer import replace_mesh


class MeshEdit:
    bl_options = {'REGISTER', 'UNDO'}
    planar_shortcut: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and len(context.objects_in_mode) == 1

    def invoke(self, context, event):
        if (event.ctrl and not self.planar_shortcut) or context.area.type != 'VIEW_3D':
            return context.window_manager.invoke_props_dialog(self)
        self.mesh = context.edit_object.data
        self.live = bmesh.from_edit_mesh(self.mesh)
        index_mesh(self.live)
        try:
            check_mesh(self.mesh, self.live)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.snapshot = self.live.copy()
        index_mesh(self.snapshot)
        self.preview_valid = False
        self.preview_error = ""
        self.preview_changed = False
        if hasattr(self, 'distance'):
            self.requested_distance = 0.0
            self.last_x = event.mouse_x
            self.distance = 0
            if hasattr(self, 'mode'):
                self.mode = 'MERGE' if sum(v.select for v in self.live.verts) == 2 else 'RIP'
            self.drag_scale = max((e.calc_length() for e in self.live.edges
                                   if any(v.select for v in e.verts)), default=1) / 200
            self.update_preview(context)
            context.window_manager.modal_handler_add(self)
            return {'RUNNING_MODAL'}
        self.update_preview(context)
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
        scalar = drag and getattr(self, 'mode', '') != 'MERGE'
        limited = False
        trial = None
        if not scalar or self.distance:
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
                self.preview_changed = self.preview_valid = True
            finally:
                trial.free()
        elif self.preview_changed:
            replace_mesh(self.live, self.snapshot)
            self.preview_changed = False
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=True)
        if drag:
            label = self.preview_error or f"Offset {self.distance:+.5g}"
            if limited:
                label += " (limit)"
            if hasattr(self, 'mode'):
                label = f"{self.mode}   M: switch mode   {label}"
            context.area.header_text_set(label + "   " + gesture.HINT)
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
        if event.type == 'MOUSEMOVE' and getattr(self, 'mode', '') != 'MERGE':
            self.requested_distance += (event.mouse_x-self.last_x)*self.drag_scale*gesture.gain(event)
            self.distance = self.requested_distance
            self.last_x = event.mouse_x
            self.update_preview(context)
        elif gesture.pressed(event):
            if event.type == 'M' and hasattr(self, 'mode'):
                self.mode = 'MERGE' if self.mode == 'RIP' else 'RIP'
                self.last_x = event.mouse_x
                self.update_preview(context)
            elif event.type in gesture.CONFIRM:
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
        ('ACTIVE', "Active Face", ""), ('AVERAGE', "Average", "")], default='AVERAGE')
    strict: bpy.props.BoolProperty(name="Lock Neighbor Normals", default=False,
        description="Keep neighboring planes fixed, including those of triangles and warped faces")

    def execute(self, context):
        self.adaptive = context.window_manager.ngon_adaptive
        return ImmediateEdit.execute(self, context)


def check_mesh(mesh, bm):
    if mesh.shape_keys:
        raise ValueError("Shape keys are unsupported")
    if any(v.hide for v in bm.verts):
        raise ValueError("Reveal hidden geometry first")


def selected(bm, count):
    faces = [f for f in bm.faces if f.select]
    if len(faces) != count:
        raise ValueError(f"Select exactly {count} face(s)")
    return faces


def corner(bm):
    verts = [v for v in bm.verts if v.select]
    face = bm.faces.active
    if len(verts) != 1 or face is None or face not in verts[0].link_faces:
        raise ValueError("Make a face active, then select only one of its vertices")
    return face.index, verts[0].index


def change_plane(bm, face, target, max_travel=None):
    from ..geometry.constraints import fit
    index = face.index
    commit(bm, lambda mesh: fit({mesh.faces[index]: target}, max_travel=max_travel))
