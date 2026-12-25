import bpy
from .menus import draw_tools


class NGON_PT_tools(bpy.types.Panel):
    bl_label = "Planar Modeling"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "N-Gon"

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def draw(self, context):
        draw_tools(self.layout)
