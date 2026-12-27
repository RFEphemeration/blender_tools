from math import radians
import bpy
import bmesh
from ..geometry.topology import index_mesh
from ..geometry.transfer import replace_mesh
from .common import MeshEdit, ImmediateEdit
from . import gesture
from ..simplification.normal_clustering import direction_count
from ..simplification.objective import Goals
from ..simplification.optimizer import plan


def units():
    return bpy.props.EnumProperty(items=[
        ('COUNT', 'Count', 'Absolute number'),
        ('RATIO', 'Ratio', 'Fraction of the input count, from zero to one')])


def ratio(label):
    return bpy.props.FloatProperty(name=label, subtype='FACTOR', min=0, max=1, default=.5,
                                   description="Fraction to retain, rounded to the nearest count")


class CleanPlanes(ImmediateEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_clean_planes"
    bl_label = "Merge by Normal Angle"
    bl_description = "Merge adjacent nearly planar faces without simplifying other features"

    angle: bpy.props.FloatProperty(name="Maximum Angle", subtype='ANGLE',
                                    min=0, max=radians(45), default=radians(1))
    selected_only: bpy.props.BoolProperty(name="Selected Faces Only", default=False)

    def apply_edit(self, bm):
        from ..simplification.cleanup import clean_planes
        count = clean_planes(bm, self.angle, self.selected_only)
        self.report({'INFO'}, f"Removed {count} internal edges")


def selected_component(bm):
    selected = {v for v in bm.verts if v.select}
    if not selected:
        selected = {v for v in bm.verts if not v.hide}
    queue = list(selected)
    while queue:
        v = queue.pop()
        if v.hide or any(f.hide for f in v.link_faces):
            raise ValueError("Reveal hidden geometry on the selected island first")
        for edge in v.link_edges:
            w = edge.other_vert(v)
            if w not in selected:
                selected.add(w)
                queue.append(w)
    if not selected:
        raise ValueError("Select a visible island")
    return selected


_inspections = {}


class SimplifySettings(bpy.types.Operator):
    bl_idname = "mesh.ngon_simplify_settings"
    bl_label = "Simplify Settings"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        self.owner = _inspections.get(context.area.as_pointer())
        if self.owner is None:
            return {'CANCELLED'}
        self.saved = {p.identifier: getattr(self.owner, p.identifier)
                      for p in self.owner.properties.bl_rna.properties
                      if p.identifier != 'rna_type' and not p.is_hidden}
        return context.window_manager.invoke_props_dialog(self, width=360, confirm_text="Compute Preview")

    def draw(self, context):
        self.owner.controls(self.layout)

    def cancel(self, context):
        for name, value in self.saved.items():
            setattr(self.owner, name, value)

    def execute(self, context):
        self.owner.update_preview(context)
        self.owner.status(context)
        return {'FINISHED'}


class Simplify(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_simplify"
    bl_label = "Simplify Vertices and Normals"

    vertices_mode: units()
    vertices_ratio: ratio("Vertex Ratio")
    vertices: bpy.props.IntProperty(name="Target Vertices", min=3, default=32)
    faces_mode: units()
    faces_ratio: ratio("Face Ratio")
    faces: bpy.props.IntProperty(name="Target Faces (0 disables)", min=0, default=0)
    merge_angle: bpy.props.FloatProperty(name="Face Merge Angle", subtype='ANGLE',
                                         min=0, max=radians(90), default=radians(5))
    directions_mode: units()
    directions_ratio: ratio("Direction Ratio")
    directions: bpy.props.IntProperty(name="Target Directions", min=1, default=8)
    angle: bpy.props.FloatProperty(name="Normal Tolerance", subtype='ANGLE',
                                   default=radians(0.1), min=0.000001, max=radians(45))
    preservation: bpy.props.FloatProperty(name="Shape Weight", default=1, min=0)
    steps_mode: units()
    steps_ratio: bpy.props.FloatProperty(name="Edit Budget Ratio", subtype='FACTOR', min=0,
        max=1, default=.05, description="Maximum edits as a fraction of starting vertices")
    steps: bpy.props.IntProperty(name="Maximum Edits (0 auto)", default=0, min=0, soft_max=100,
        description="Zero allows the requested vertex reduction, with a minimum budget of five edits")
    batch_size: bpy.props.IntProperty(name="Batch Size", default=256, min=1, max=1024,
        description="Maximum independent edits per search round. Use 1 for exhaustive single edits")

    def preview_dialog(self, context):
        _inspections[context.area.as_pointer()] = self
        self.status(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def status(self, context):
        message = self.preview_error or self.summary
        context.area.header_text_set(f"Simplify   {message}   Tab: settings   MMB: orbit   " + gesture.CONFIRM_HINT)

    def execute(self, context):
        if getattr(self, 'snapshot', None) is None or not self.preview_valid:
            return MeshEdit.execute(self, context)
        return self.finish_preview(context, True)

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE',
                          'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE'}:
            return {'PASS_THROUGH'}
        if event.type == 'TAB' and gesture.pressed(event):
            bpy.ops.mesh.ngon_simplify_settings('INVOKE_DEFAULT')
            return {'RUNNING_MODAL'}
        if event.type in gesture.CANCEL:
            return self.finish_preview(context, False)
        if event.type in gesture.CONFIRM and gesture.pressed(event):
            if self.preview_valid:
                return self.finish_preview(context, True)
        return {'RUNNING_MODAL'}

    def finish_preview(self, context, accept):
        _inspections.pop(context.area.as_pointer(), None)
        context.area.header_text_set(None)
        return MeshEdit.finish_preview(self, context, accept)

    def targets(self, bm):
        def count(key, total, minimum=1):
            if getattr(self, key + '_mode') == 'COUNT':
                return getattr(self, key)
            return max(minimum, int(total * getattr(self, key + '_ratio') + .5))

        n = len(bm.verts)
        directions = direction_count(bm.faces, self.angle) if self.directions_mode == 'RATIO' else 0
        vertices = count('vertices', n, 3)
        return Goals(vertices, count('directions', directions),
                     self.angle, self.preservation, count('steps', n) or max(5, n-vertices),
                     count('faces', len(bm.faces)), self.merge_angle, self.batch_size)

    def draw(self, context):
        self.controls(self.layout)

    def controls(self, layout):
        for key in ("vertices", "faces", "directions", "steps"):
            row = layout.row(align=True)
            relative = getattr(self, key + '_mode') == 'RATIO'
            row.prop(self, key + '_ratio' if relative else key)
            row.prop(self, key + '_mode', text="")
        for key in ('batch_size', 'angle', 'merge_angle', 'preservation'):
            layout.prop(self, key)
        message = getattr(self, 'preview_error', '') or getattr(self, 'summary', '')
        if message:
            layout.label(text=message)

    def check(self, context):
        return True

    def apply_edit(self, bm):
        scope = selected_component(bm)
        if len(scope) == len(bm.verts):
            return self.optimize(bm)
        index_mesh(bm)
        part = bm.copy()
        combined = bm.copy()
        temp = bpy.data.meshes.new("Island preview")
        try:
            ids = {v.index for v in scope}
            bmesh.ops.delete(part, geom=[v for i,v in enumerate(part.verts) if i not in ids], context='VERTS')
            index_mesh(part)
            if not self.optimize(part):
                return
            bmesh.ops.delete(combined, geom=[v for i,v in enumerate(combined.verts) if i in ids], context='VERTS')
            index_mesh(part)
            start = len(combined.faces)
            part.to_mesh(temp)
            combined.from_mesh(temp)
            index_mesh(combined)
            if part.faces.active is not None:
                combined.faces.active = combined.faces[start + part.faces.active.index]
            replace_mesh(bm, combined)
        finally:
            bpy.data.meshes.remove(temp)
            combined.free()
            part.free()

    def optimize(self, bm):
        self.resolved = self.targets(bm)
        edits, vertices, directions = plan(bm, self.resolved)
        self.summary = f"{edits} edits, {vertices} vertices, {len(bm.faces)} faces, {directions} directions"
        if getattr(self, 'snapshot', None) is None:
            self.report({'INFO'}, self.summary)
        return edits
