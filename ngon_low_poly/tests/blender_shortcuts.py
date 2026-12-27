"""Verify keymap lifecycle and routing using edit-mode selections."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
addon.register()
from ngon_low_poly.ui import shortcuts as ui

assert len(ui.bindings) == len(ui.SHORTCUTS)
for km, item in ui.bindings:
    assert item.idname == 'mesh.ngon_shortcut' and item.active
region = NS(type='UI', width=280, active_panel_category=ui.CATEGORY)
ctx = NS(area=NS(type='VIEW_3D',regions=[region]),space_data=NS(show_region_ui=True),
         objects_in_mode=[1],mode='EDIT_MESH')
assert ui.enabled(ctx)
region.active_panel_category = 'Item'
assert not ui.enabled(ctx)
region.active_panel_category = ui.CATEGORY
ctx.space_data.show_region_ui = False
assert not ui.enabled(ctx)

bpy.ops.object.mode_set(mode='EDIT')
assert 'DEFAULT_CLOSED' in addon.ui.panels.NGON_PT_brush.bl_options
for adaptive in (True, False):
    layouts = []
    for width in (180, 340):
        commands, rows = [], []
        layout = NS(prop=lambda *args: None, label=lambda **kw: None,
                    operator=lambda name, text: commands.append(name))
        layout.column = lambda align: layout
        layout.row = lambda align: rows.append(True) or layout
        panel_context = NS(region=NS(width=width), preferences=NS(system=NS(ui_scale=1)),
                           window_manager=NS(ngon_adaptive=adaptive))
        addon.ui.panels.NGON_PT_tools.draw(NS(layout=layout), panel_context)
        assert len(rows) == (2 if width == 340 else 0)
        assert len(set(commands)) == len(commands) == 14
        assert sum(name.endswith('_topology') for name in commands) == (5 if adaptive else 0)
        layouts.append(commands)
    assert layouts[0] == layouts[1]
native = addon.ui.panels.NGON_PT_native
assert native.is_registered and 'DEFAULT_CLOSED' in native.bl_options
buttons = []
col = NS(operator=lambda name, text: buttons.append(name))
native.draw(NS(layout=NS(column=lambda align: col)), bpy.context)
assert buttons == ['mesh.face_make_planar','mesh.dissolve_limited','mesh.decimate']
assert all(getattr(bpy.ops.mesh,name.split('.')[1]).poll() for name in buttons)
bm = bmesh.from_edit_mesh(bpy.context.edit_object.data)
for kind, seq, commands in [
        ('FACE',bm.faces,dict(MOVE='ngon_translate',ROTATE='ngon_rotate')),
        ('EDGE',bm.edges,dict(MOVE='ngon_move_edge',ROTATE='ngon_rotate_edge',DISSOLVE='ngon_dissolve_edge',
                              CUT='ngon_slide_cut',MERGE='ngon_merge_vertices')),
        ('VERT',bm.verts,dict(MOVE='ngon_move_vertex',RIP='vertex_rip_merge_keep_normals',
                              CUT='ngon_slide_cut',DISSOLVE='ngon_dissolve_vertex'))]:
    bpy.ops.mesh.select_mode(type=kind)
    bpy.ops.mesh.select_all(action='DESELECT')
    seq.ensure_lookup_table()
    seq[0].select_set(True)
    for action, name in commands.items():
        assert ui.command(action,bm,False) == name
        assert 'planar_shortcut' in getattr(bpy.ops.mesh,name).get_rna_type().properties
        if action in ('MOVE','ROTATE'):
            assert ui.command(action,bm,True) == name + '_topology'
bpy.ops.mesh.select_mode(type='EDGE')
bpy.ops.mesh.select_all(action='DESELECT')
bm.edges.ensure_lookup_table()
for edge in bm.edges[:2]:
    edge.select_set(True)
assert ui.command('MOVE',bm,True) == 'ngon_move_edge_topology'
bpy.ops.mesh.select_mode(type='FACE')
bpy.ops.mesh.select_all(action='DESELECT')
bm.faces.ensure_lookup_table()
for face in bm.faces[:3]:
    face.select_set(True)
assert ui.command('MERGE',bm,True) == 'ngon_merge'
assert ui.command('MOVE',bm,True) == 'ngon_translate_topology'
assert ui.command('ROTATE',bm,False) == 'ngon_rotate'
assert ui.command('RIP',bm,True) == 'vertex_rip_merge_keep_normals'
bpy.ops.mesh.select_mode(type='EDGE')
bpy.ops.mesh.select_all(action='DESELECT')
edge = next(iter(bm.edges))
edge.select_set(True)
bm.select_history.add(edge)
assert bpy.ops.mesh.ngon_slide_cut(depth=.25) == {'FINISHED'}
assert bm.select_mode == {'EDGE'}
for adaptive in (False, True):
    suffix = '_topology' if adaptive else ''
    assert ui.command('MOVE', bm, adaptive) == 'ngon_translate' + suffix
    assert ui.command('ROTATE', bm, adaptive) == 'ngon_rotate' + suffix
assert bpy.ops.mesh.ngon_translate_topology(distance=.03) == {'FINISHED'}
assert ui.command('MOVE', bm, True) == 'ngon_translate_topology'
bm.select_history.clear()
bm.select_history.add(bm.faces.active.edges[0])
assert ui.command('MOVE', bm, True) == 'ngon_move_edge_topology'
# Dissolve a diagonal and continue directly on the restored panel.
bpy.ops.mesh.select_all(action='DESELECT')
panel = bm.faces.active
a, b = panel.verts[0], panel.verts[2]
bmesh.utils.face_split(panel, a, b)
diagonal = bm.edges.get((a, b))
diagonal.select_set(True)
bm.select_history.add(diagonal)
assert bpy.ops.mesh.ngon_dissolve_edge() == {'FINISHED'}
assert bm.faces.active == bm.select_history.active and bm.faces.active.select
assert ui.command('MOVE', bm, True) == 'ngon_translate_topology'
assert ui.command('ROTATE', bm, True) == 'ngon_rotate_topology'
km = ui.bindings[0][0]
addon.unregister()
assert not any(i.idname == 'mesh.ngon_shortcut' for i in km.keymap_items)
assert not hasattr(bpy.types.WindowManager,'ngon_adaptive')
print("Shortcut tests passed")
