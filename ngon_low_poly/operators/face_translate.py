import bpy
from .common import MeshEdit, selected, change_plane
from ..geometry.constraints import plane


class FaceTranslate(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_translate"
    bl_label = "Translate Face Along Normal"

    distance: bpy.props.FloatProperty(name="Distance", default=0.1, subtype='DISTANCE')

    def apply_edit(self, bm):
        face, = selected(bm, 1)
        change_plane(bm, face, plane(face).translated(self.distance))
