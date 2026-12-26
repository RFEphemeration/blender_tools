import bpy


def draw_tools(layout):
    layout.operator_context = 'INVOKE_DEFAULT'
    layout.operator("mesh.ngon_translate")
    layout.operator("mesh.ngon_translate_topology")
    layout.operator("mesh.ngon_rotate")
    layout.operator("mesh.ngon_rotate_topology")
    layout.operator("mesh.ngon_merge")
    layout.operator("mesh.ngon_transfer_normal")
    layout.operator("mesh.ngon_make_planar")
    layout.separator()
    layout.operator("mesh.ngon_move_edge")
    layout.operator("mesh.ngon_move_edge_topology")
    layout.operator("mesh.ngon_rotate_edge")
    layout.operator("mesh.ngon_rotate_edge_topology")
    layout.operator("mesh.ngon_slide_cut")
    layout.operator("mesh.ngon_dissolve_edge")
    layout.separator()
    layout.operator("mesh.move_keep_normals")
    layout.operator("mesh.ngon_dissolve_vertex")
    layout.operator("mesh.vertex_rip_merge_keep_normals")
    layout.separator()
    layout.operator("mesh.ngon_simplify")
    layout.operator("mesh.ngon_clean_planes")


class NGON_MT_tools(bpy.types.Menu):
    bl_label = "Planar Modeling"

    def draw(self, context):
        draw_tools(self.layout)


def menu(self, context):
    self.layout.menu("NGON_MT_tools")
