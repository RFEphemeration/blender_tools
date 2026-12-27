"""Run with blocked edge move.blend open. Exercise copies only."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import bpy
from mathutils import Vector
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh
from ngon_low_poly.geometry.constraints import warped

addon.register()
source = bmesh.from_edit_mesh(bpy.context.edit_object.data)
cls = addon.operators.edge_transform.EdgeMoveTopology
ctx = NS(area=NS(header_text_set=lambda text: None))


def event(key, x=0):
    return NS(type=key, value='PRESS', mouse_x=x, mouse_y=0, shift=False)


def check(slide, pixels):
    bm = source.copy()
    try:
        index_mesh(bm)
        tool = type('Drag', cls.__bases__[:-1], {
            'adaptive': True, 'parallel': False, 'patch': False,
            'refresh': lambda self, context: self.bm.normal_update(),
            'refresh_patch': lambda self, context, replaced: self.refresh(context),
            'report': lambda self, level, message: print(message)})()
        tool.bm = bm
        tool.single_edge = True
        if slide:
            tool.start_patch(ctx, event('G'), 'SLIDE')
        else:
            tool.face = tool.reference_face(bm)
            tool.capture_geometry()
            tool.begin_drag(ctx)
            tool.direction = 'D'
            tool.last_mouse = Vector((0,0))
            tool.grab_mode = 'PUSH'
            tool.pixels = tool.last_x = tool.distance = 0
            tool.offset = (0,0,0)
        original = sorted(tuple(v.co) for v in bm.verts if v.select)
        tool.modal(ctx, event('MOUSEMOVE', pixels))
        preview = sorted(tuple(v.co) for v in bm.verts if v.select)
        assert len(preview) == 2 and preview != original
        if slide:
            forward = {v:v.co.copy() for v in tool.coords}
            tool.modal(ctx, event('MOUSEMOVE', -pixels))
            assert tool.extend
            for v, start in tool.coords.items():
                assert (v.co + forward[v] - 2*start).length < 1e-5
            tool.modal(ctx, event('MOUSEMOVE', pixels))
            assert not tool.extend
        else:
            assert not tool.limited
        assert tool.modal(ctx, event('LEFTMOUSE', pixels)) == {'FINISHED'}
        assert sorted(tuple(v.co) for v in bm.verts if v.select) == preview
        assert all(e.is_manifold for e in bm.edges)
        if slide:
            assert all(not warped(f) for v in bm.verts if v.select for f in v.link_faces)
            budget = 6 if Path(bpy.data.filepath).stem == "complex_edge" else 8
            assert len(bm.faces) <= len(source.faces) + budget
        else:
            # The old fallback exposed 12 diagonals on this 25-face mesh.
            assert len(bm.faces) <= 33
        print('G' if slide else 'GG', pixels, 'left click passed')
    finally:
        bm.free()


for slide in (False, True):
    for pixels in (-40, -2, 2, 40):
        check(slide, pixels)
addon.unregister()
