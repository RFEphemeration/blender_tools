import bpy
from .common import MeshEdit, selected
from ..geometry.topology import commit, merge


class FaceMerge(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_merge"
    bl_label = "Merge Faces Onto Plane"

    mode: bpy.props.EnumProperty(name="Normal", items=[
        ('ACTIVE', "Active Face", ""), ('AVERAGE', "Average", "")], default='AVERAGE')

    def apply_edit(self, bm):
        faces = selected(bm, 2)
        if bm.faces.active not in faces:
            raise ValueError("Make one selected face active")
        a = bm.faces.active
        faces.remove(a)
        i, j = a.index, faces[0].index
        commit(bm, lambda mesh: merge(mesh, i, j, self.mode == 'AVERAGE'))
