import bpy
from .common import ImmediateEdit
from ..geometry.strategies import merge_selection


class FaceMerge(ImmediateEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_merge"
    bl_label = "Merge Faces Onto Plane"

    mode: bpy.props.EnumProperty(name="Normal", items=[
        ('ACTIVE', "Active Face", ""), ('AVERAGE', "Average", "")], default='AVERAGE')
    strict: bpy.props.BoolProperty(name="Lock Neighbor Normals", default=False,
        description="Keep neighboring planes fixed, including those of triangles and warped faces")

    def execute(self, context):
        self.adaptive = context.window_manager.ngon_adaptive
        return ImmediateEdit.execute(self, context)

    def apply_edit(self, bm):
        indices = [f.index for f in bm.faces if f.select]
        if len(indices) < 2:
            raise ValueError("Select at least two connected faces")
        active = bm.faces.active.index if bm.faces.active else None
        if self.mode == 'ACTIVE' and active not in indices:
            raise ValueError("Make one selected face active")
        merge_selection(bm, indices, active, self.mode == 'AVERAGE', self.strict,
                        getattr(self, 'adaptive', True))
