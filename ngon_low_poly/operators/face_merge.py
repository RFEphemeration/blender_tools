import bpy
from .common import MeshEdit, selected
from ..geometry.topology import commit, merge


class FaceMerge(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_merge"
    bl_label = "Merge Faces Onto Plane"

    mode: bpy.props.EnumProperty(name="Normal", items=[
        ('ACTIVE', "Active Face", ""), ('AVERAGE', "Average", "")], default='AVERAGE')
    strict: bpy.props.BoolProperty(name="Lock Neighbor Normals", default=False,
        description="Cancel instead of allowing neighboring triangles to change orientation")

    def apply_edit(self, bm):
        faces = selected(bm, 2)
        if bm.faces.active not in faces:
            raise ValueError("Make one selected face active")
        a = bm.faces.active
        faces.remove(a)
        i, j = a.index, faces[0].index
        def edit(mesh):
            face = merge(mesh, i, j, self.mode == 'AVERAGE', self.strict)
            face.select_set(True)
            mesh.faces.active = face
        commit(bm, edit)
