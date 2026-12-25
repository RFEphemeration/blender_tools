import bpy


def draw_tools(layout):
    layout.operator("mesh.ngon_translate")
    layout.operator("mesh.ngon_rotate")
    layout.operator("mesh.ngon_merge")
    layout.separator()
    layout.operator("mesh.move_keep_normals")
    layout.operator("mesh.vertex_rip_merge_keep_normals")
    layout.separator()
    layout.operator("mesh.ngon_simplify")


class NGON_MT_tools(bpy.types.Menu):
    bl_label = "Planar Modeling"

    def draw(self, context):
        draw_tools(self.layout)


def menu(self, context):
    self.layout.menu("NGON_MT_tools")
