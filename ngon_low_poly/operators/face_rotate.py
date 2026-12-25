import bpy
from .common import MeshEdit, selected, change_plane
from ..geometry.constraints import plane


class FaceRotate(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_rotate"
    bl_label = "Rotate Face Plane"

    angle: bpy.props.FloatProperty(name="Angle", default=0.1, subtype='ANGLE')
    axis: bpy.props.FloatVectorProperty(name="Local Axis", default=(1, 0, 0))
    use_center: bpy.props.BoolProperty(name="Pivot at Face Center", default=True)
    pivot: bpy.props.FloatVectorProperty(name="Local Pivot", subtype='XYZ')

    def apply_edit(self, bm):
        face, = selected(bm, 1)
        pivot = face.calc_center_median() if self.use_center else self.pivot
        change_plane(bm, face, plane(face).rotated(self.axis, pivot, self.angle))
