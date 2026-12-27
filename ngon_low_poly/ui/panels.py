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
        if context.window_manager.ngon_adaptive:
            layout.prop(context.window_manager, "ngon_face_resolution")
            layout.prop(context.window_manager, "ngon_min_width")
        suffix = "_topology" if context.window_manager.ngon_adaptive else ""
        for title, commands in (
            ("Face", [("ngon_translate"+suffix, "Translate   G"), ("ngon_rotate"+suffix, "Rotate   R"),
                      ("ngon_merge", "Merge   M"), ("ngon_make_planar", "Make Planar"),
                      ("ngon_transfer_normal", "Transfer Face Normal")]),
            ("Edge", [("ngon_move_edge"+suffix, "Move   G"), ("ngon_rotate_edge"+suffix, "Rotate   R"),
                      ("ngon_dissolve_edge", "Dissolve   Ctrl X")]),
            ("Vertex", [("ngon_move_vertex"+suffix, "Move   G"), ("vertex_rip_merge_keep_normals", "Rip / Merge   V / M"),
                        ("ngon_dissolve_vertex", "Dissolve   Ctrl X")]),
            ("Mesh", [("ngon_slide_cut", "Cut and Slide   Ctrl B"), ("ngon_simplify", "Simplify"),
                      ("ngon_clean_planes", "Merge by Normal Angle")]),
        ):
            layout.label(text=title)
            col = layout.column(align=True)
            # Keep paired transforms together when both labels fit.
            width = context.region.width / context.preferences.system.ui_scale
            if title in {'Face', 'Edge'} and width >= 260:
                row = col.row(align=True)
                for name, label in commands[:2]:
                    row.operator("mesh."+name, text=label)
                commands = commands[2:]
            for name, label in commands:
                col.operator("mesh."+name, text=label)


class NGON_PT_brush(bpy.types.Panel):
    bl_options = {'DEFAULT_CLOSED'}
    bl_label = "Sculpt Brushes"
    bl_parent_id = "NGON_PT_tools"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'INVOKE_DEFAULT'
        settings = context.window_manager.ngon_brush
        row = layout.row(align=True)
        row.operator("mesh.ngon_brush", text="Simplify").variation = False
        row.operator("mesh.ngon_brush", text="Facets").variation = True
        layout.prop(settings, "radius")
        layout.label(text="Target ratios")
        col = layout.column(align=True)
        for key in ('vertex_ratio', 'face_ratio', 'normal_ratio'):
            col.prop(settings, key, slider=True)
        layout.prop(settings, "merge_angle")
        layout.label(text="Facet variations")
        layout.prop(settings, "noise", slider=True)
        layout.prop(settings, "seed")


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
