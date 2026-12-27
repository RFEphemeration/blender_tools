import bpy
from .common import RegionEdit
from ..geometry.strategies import merge_selection


class FaceMerge(RegionEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_merge"
    bl_label = "Merge Faces Onto Plane"

    mode: bpy.props.EnumProperty(name="Normal", items=[
        ('AUTO', "Fewest Faces", "Prefer Active Face on ties"),
        ('ACTIVE', "Active Face", "Use the active plane"),
        ('AVERAGE', "Average", "Weight normals by area")], default='AUTO', options={'SKIP_SAVE'})

    def apply_edit(self, bm):
        indices = [f.index for f in bm.faces if f.select]
        if len(indices) < 2:
            raise ValueError("Select at least two connected faces")
        active = bm.faces.active.index if bm.faces.active else None
        if self.mode == 'ACTIVE' and active not in indices:
            # Box selection can leave the previous active face outside the region.
            # Keep Adjust Last Operation in sync with the normal actually used.
            self.mode = 'AVERAGE'
            self.report({'INFO'}, "Using Average because no selected face is active")
        merge_selection(bm, indices, active, None if self.mode == 'AUTO' else self.mode == 'AVERAGE', self.strict,
                        getattr(self, 'adaptive', True), report=lambda text: self.report({'INFO'}, text))
