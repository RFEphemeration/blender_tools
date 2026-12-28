"""Run with face rotate.blend open. Only edit disposable BMesh copies."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ngon_low_poly.geometry.constraints import plane, warped
from ngon_low_poly.geometry.topology import index_mesh
from ngon_low_poly.operators.face_rotate import FaceRotate
from ngon_low_poly.operators.face_rotate_topology import FaceRotateTopology, RotationSession


source = bmesh.from_edit_mesh(bpy.context.edit_object.data)
ctx = NS(area=NS(header_text_set=lambda text: None))


def check(cls, cancel):
    bm = source.copy()
    try:
        index_mesh(bm)
        methods = {k:v for k,v in vars(cls).items() if not k.startswith('_')}
        methods['refresh'] = lambda self, context: self.bm.normal_update()
        tool = type('Drag', cls.__bases__[:-1], methods)()
        tool.bm = bm
        tool.face = tool.reference_face(bm)
        tool.capture_geometry()
        assert len(tool.initial_corners) == 6 and len(tool.twisted) == 4
        original = sorted(tuple(v.co) for v in bm.verts)
        stationary = {tuple(v.co) for v in bm.verts if v not in tool.face.verts}
        if tool.adaptive:
            # The four warped supports have no fixed-plane solution.
            # Retain this as a reference test of the retired fitting path.
            tool.session = RotationSession(bm, tool.face, 'AUTO')
        tool.use_center = True
        tool.axis_name = 'D'
        for axis in ((1,0,0), (0,1,0), (0,0,1), (1,1,1)):
            for angle in (-.1, -.01, .01, .1):
                tool.angle, tool.axis = angle, axis
                expected = tool.initial_plane.rotated(axis, tool.initial_center, angle)
                tool.preview(ctx)
                assert not tool.limited and not tool.error
                face = bm.faces.active
                assert face.select and len(face.verts) == 6
                assert (face.normal - Vector(expected.normal)).length < 1e-5
                assert abs(plane(face).offset - expected.offset) < 1e-5
                visible = [f for f in bm.faces if not f.hide]
                assert sum(warped(f) for f in visible) <= (0 if tool.adaptive else 4), (tool.adaptive,axis,angle)
                assert stationary == {tuple(v.co) for v in bm.verts
                                      if not v.hide and v not in face.verts}
        preview = sorted(tuple(v.co) for v in bm.verts if not v.hide)
        event = NS(type='ESC' if cancel else 'LEFTMOUSE', value='PRESS')
        assert tool.modal(ctx, event) == ({'CANCELLED'} if cancel else {'FINISHED'})
        assert sorted(tuple(v.co) for v in bm.verts) == (original if cancel else preview)
        assert all(e.is_manifold and e.is_contiguous for e in bm.edges)
        assert bm.faces.active.select and not any(f.hide for f in bm.faces)
        if not cancel:
            # Each new invocation must pick up the committed selection,
            # even after the first edit has removed all warped neighbors.
            size = len(bm.verts), len(bm.faces)
            for axis, angle in [((1,0,0), .025), ((0,1,0), -.025),
                                ((0,0,1), .04), ((1,1,1), -.04)]:
                index_mesh(bm)
                face = bm.faces.active
                expected = plane(face).rotated(axis, face.calc_center_median(), angle)
                next_tool = type(tool)()
                next_tool.use_center = True
                next_tool.axis, next_tool.angle = axis, angle
                if tool.adaptive:
                    reference = RotationSession(bm, face, 'AUTO')
                    reference.commit(reference.generate, expected)
                else:
                    next_tool.apply_edit(bm)
                index_mesh(bm)
                assert (len(bm.verts), len(bm.faces)) == size
                assert [f for f in bm.faces if f.select] == [bm.faces.active]
                assert (bm.faces.active.normal-Vector(expected.normal)).length < 1e-5
                assert sum(warped(f) for f in bm.faces) <= (0 if tool.adaptive else 4)
                assert all(e.is_manifold and e.is_contiguous for e in bm.edges)
        print(cls.bl_idname, event.type, 'passed')
    finally:
        bm.free()


for operator in (FaceRotate, FaceRotateTopology):
    check(operator, True)
    check(operator, False)
