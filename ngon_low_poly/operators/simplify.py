from math import radians
import bpy
from .common import MeshEdit
from ..geometry.topology import index_mesh
from ..simplification.objective import Goals
from ..simplification.optimizer import plan


class Simplify(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_simplify"
    bl_label = "Simplify Vertices and Normals"

    vertices: bpy.props.IntProperty(name="Target Vertices", min=3, default=32)
    faces: bpy.props.IntProperty(name="Target Faces (0 disables)", min=0, default=0)
    merge_angle: bpy.props.FloatProperty(name="Face Merge Angle", subtype='ANGLE',
                                         min=0, max=radians(90), default=radians(5))
    directions: bpy.props.IntProperty(name="Target Directions", min=1, default=8)
    angle: bpy.props.FloatProperty(name="Normal Tolerance", subtype='ANGLE',
                                   default=radians(0.1), min=0.000001, max=radians(45))
    preservation: bpy.props.FloatProperty(name="Shape Weight", default=1, min=0)
    steps: bpy.props.IntProperty(name="Maximum Edits", default=5, min=1, max=100)

    def apply_edit(self, bm):
        edits, vertices, directions = plan(bm, Goals(
            self.vertices, self.directions, self.angle, self.preservation, self.steps,
            self.faces, self.merge_angle))
        for edit in edits:
            edit(bm)
            index_mesh(bm)
        self.report({'INFO'}, f"{len(edits)} edits, {vertices} vertices, {len(bm.faces)} faces, {directions} directions")
