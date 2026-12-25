import bpy
from .shortcuts import CATEGORY


class NGON_PT_tools(bpy.types.Panel):
    bl_label = "Planar Modeling"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'INVOKE_DEFAULT'
        layout.prop(context.window_manager, "ngon_adaptive")
        suffix = "_topology" if context.window_manager.ngon_adaptive else ""
        for title, commands in (
            ("Face", [("ngon_translate"+suffix, "Translate   G"), ("ngon_rotate"+suffix, "Rotate   R"),
                      ("ngon_merge", "Merge   M"), ("ngon_make_planar", "Make Planar")]),
            ("Edge", [("ngon_move_edge"+suffix, "Move   G"), ("ngon_rotate_edge"+suffix, "Rotate   R"),
                      ("ngon_dissolve_edge", "Dissolve   Ctrl X")]),
            ("Vertex", [("move_keep_normals", "Slide   G"), ("vertex_rip_merge_keep_normals", "Rip / Merge   V / M"),
                        ("ngon_dissolve_vertex", "Dissolve   Ctrl X")]),
            ("Mesh", [("ngon_slide_cut", "Cut and Slide   Ctrl B"), ("ngon_simplify", "Simplify")]),
        ):
            layout.label(text=title)
            col = layout.column(align=True)
            for name, label in commands:
                col.operator("mesh."+name, text=label)


class NGON_PT_native(bpy.types.Panel):
    bl_label = "Blender Tools"
    bl_parent_id = "NGON_PT_tools"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        col = self.layout.column(align=True)
        col.operator("mesh.face_make_planar", text="Make Faces Planar")
        col.operator("mesh.dissolve_limited", text="Limited Dissolve")
        col.operator("mesh.decimate", text="Decimate Geometry")
