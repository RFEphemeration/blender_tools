"""Addon keymaps restricted to the visible Planar Modeling sidebar."""
import bpy
import bmesh

CATEGORY = "Planar Modeling"
bindings = []
SHORTCUTS = (
    ('G', False, False, 'MOVE'),
    ('R', False, False, 'ROTATE'),
    ('F', False, False, 'CONNECT'),
    ('M', False, False, 'MERGE'),
    ('B', True, False, 'CUT'),
    ('B', True, True, 'CUT'),
    ('X', True, False, 'DISSOLVE'),
    ('V', False, False, 'RIP'),
)


def enabled(context):
    if context.mode != 'EDIT_MESH' or len(context.objects_in_mode) != 1:
        return False
    area = context.area
    if not area or area.type != 'VIEW_3D' or not context.space_data.show_region_ui:
        return False
    return any(r.type == 'UI' and r.width > 1 and
               getattr(r, 'active_panel_category', None) == CATEGORY for r in area.regions)


def command(action, bm, adaptive):
    nv = sum(v.select for v in bm.verts)
    ne = sum(e.select for e in bm.edges)
    nf = sum(f.select for f in bm.faces)
    edge = ne == 1 and nv == 2
    if action in {'MOVE', 'ROTATE'}:
        # Cut and Slide leaves its new panel active in the original
        # selection mode. An explicitly picked perimeter still moves as edges.
        active = bm.faces.active
        panel = (nf == 1 and active is not None and active.select
                 and bm.select_history.active == active and nv == ne == len(active.verts))
        if nf > 1 and 'FACE' in bm.select_mode:
            op = 'ngon_translate' if action == 'MOVE' else 'ngon_rotate'
        elif (not panel and action == 'MOVE' and ne and 'EDGE' in bm.select_mode
                and nv == len({v for e in bm.edges if e.select for v in e.verts})):
            op = 'ngon_move_edge'
        elif nf == 1:
            op = 'ngon_translate' if action == 'MOVE' else 'ngon_rotate'
        elif edge:
            op = 'ngon_move_edge' if action == 'MOVE' else 'ngon_rotate_edge'
        elif nv == 1 and action == 'MOVE':
            op = 'ngon_move_vertex'
        else:
            return None
        return op + ('_topology' if adaptive else '')
    if action == 'CONNECT' and nv == 2 and not ne:
        a, b = (v for v in bm.verts if v.select)
        if not bm.edges.get((a,b)) and set(a.link_faces).intersection(b.link_faces):
            return 'ngon_connect'
    if action == 'CUT' and (edge or nv == 1):
        return 'ngon_slide_cut'
    if action == 'DISSOLVE':
        if edge:
            return 'ngon_dissolve_edge'
        if nv == 1:
            return 'ngon_dissolve_vertex'
    if action == 'MERGE' and nv >= 2 and ('VERT' in bm.select_mode or nf < 2):
        return 'ngon_merge_vertices'
    if action == 'MERGE' and nf >= 2:
        return 'ngon_merge'
    if action == 'RIP' and (nv == 1 or nf):
        return 'vertex_rip_merge_keep_normals'
    return None


class PlanarShortcut(bpy.types.Operator):
    bl_idname = "mesh.ngon_shortcut"
    bl_label = "Planar Modeling Shortcut"
    bl_options = {'INTERNAL'}
    action: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return enabled(context)

    def invoke(self, context, event):
        bm = bmesh.from_edit_mesh(context.edit_object.data)
        name = command(self.action, bm, context.window_manager.ngon_adaptive)
        if not name:
            return {'PASS_THROUGH'}
        # Let the actual edit own its undo entry and Adjust Last Operation
        # panel. The shortcut dispatcher is deliberately not registered.
        options = {}
        if self.action == 'RIP' and any(f.select for f in bm.faces):
            from mathutils import Vector
            from ..operators.projection import DragView
            view = DragView(context)
            mouse = Vector((event.mouse_x-view.region.x, event.mouse_y-view.region.y)) - view.size
            face = bm.faces.active
            if face is None or not face.select:
                face = next(f for f in bm.faces if f.select)
            bm.verts.index_update()
            hits = [((hit[0]-mouse).length, v.index) for v in face.verts
                    if (hit := view.project(v.co)) is not None]
            if hits:
                options['corner_index'] = min(hits)[1]
        result = getattr(bpy.ops.mesh, name)('INVOKE_DEFAULT', True, planar_shortcut=True, **options)
        return {'CANCELLED'} if 'CANCELLED' in result else {'FINISHED'}


def register():
    from ..geometry.strategies import FACE_RESOLUTIONS
    bpy.types.WindowManager.ngon_face_resolution = bpy.props.EnumProperty(
        name="Face Resolution", items=FACE_RESOLUTIONS, default='AUTO',
        description="How single-face Translate and Rotate resolve neighboring geometry")
    bpy.types.WindowManager.ngon_adaptive = bpy.props.BoolProperty(
        name="Allow Topology Changes", default=True,
        description="Allow Grab, Rotate, Merge and Edge Dissolve to change neighboring topology")
    bpy.types.WindowManager.ngon_min_width = bpy.props.FloatProperty(
        name="Min Face Width", subtype='DISTANCE', min=0, default=0, precision=4,
        description="Avoid new narrow faces during adaptive transforms, in local units (zero disables)")
    config = bpy.context.window_manager.keyconfigs.addon
    if config:
        km = config.keymaps.new(name='Mesh', space_type='EMPTY')
        for key, ctrl, shift, action in SHORTCUTS:
            item = km.keymap_items.new(PlanarShortcut.bl_idname, key, 'PRESS',
                                       ctrl=ctrl, shift=shift, head=True)
            item.properties.action = action
            bindings.append((km, item))


def unregister():
    while bindings:
        km, item = bindings.pop()
        km.keymap_items.remove(item)
    del bpy.types.WindowManager.ngon_min_width
    del bpy.types.WindowManager.ngon_face_resolution
    del bpy.types.WindowManager.ngon_adaptive
