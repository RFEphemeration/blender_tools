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
                              CUT='ngon_slide_cut',MERGE='vertex_rip_merge_keep_normals')),
        ('VERT',bm.verts,dict(MOVE='move_keep_normals',RIP='vertex_rip_merge_keep_normals',
                              CUT='ngon_slide_cut',DISSOLVE='ngon_dissolve_vertex'))]:
    bpy.ops.mesh.select_mode(type=kind)
    bpy.ops.mesh.select_all(action='DESELECT')
    seq.ensure_lookup_table()
    seq[0].select_set(True)
    for action, name in commands.items():
        assert ui.command(action,bm,False) == name
        assert 'planar_shortcut' in getattr(bpy.ops.mesh,name).get_rna_type().properties
        if kind != 'VERT' and action in ('MOVE','ROTATE'):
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
km = ui.bindings[0][0]
addon.unregister()
assert not any(i.idname == 'mesh.ngon_shortcut' for i in km.keymap_items)
assert not hasattr(bpy.types.WindowManager,'ngon_adaptive')
print("Shortcut tests passed")
