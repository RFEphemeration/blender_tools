import bpy
from .common import ImmediateEdit
from ..geometry.constraints import warped
from ..geometry.topology import commit, merge_region


class FaceMerge(ImmediateEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_merge"
    bl_label = "Merge Faces Onto Plane"

    mode: bpy.props.EnumProperty(name="Normal", items=[
        ('ACTIVE', "Active Face", ""), ('AVERAGE', "Average", "")], default='AVERAGE')
    strict: bpy.props.BoolProperty(name="Lock Neighbor Normals", default=False,
        description="Keep neighboring planes fixed, including those of triangles and warped faces")

    def apply_edit(self, bm):
        indices = [f.index for f in bm.faces if f.select]
        if len(indices) < 2:
            raise ValueError("Select at least two connected faces")
        active = bm.faces.active.index if bm.faces.active else None
        if self.mode == 'ACTIVE' and active not in indices:
            raise ValueError("Make one selected face active")
        def edit(mesh, local_fit=False, flex=False):
            face = merge_region(mesh, indices, active, self.mode == 'AVERAGE', self.strict, local_fit, flex=flex)
            face.select_set(True)
            mesh.faces.active = face
        try:
            commit(bm, edit)
        except ValueError:
            if self.strict:
                raise
            if any(warped(f) for f in bm.faces if not f.select):
                commit(bm, lambda m: edit(m, True), allow_existing_warp=True)
            else:
                # Supporting planes may push rim vertices past one another.
                # Keep the rest of the mesh stationary and split bent panels.
                commit(bm, lambda m: edit(m, flex=True))
