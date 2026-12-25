"""Exercise the open Edit Mode fixture on disposable copies, never saving it."""
from pathlib import Path
import sys
import bmesh
import bpy
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.geometry.constraints import warped

addon.register()
source = bmesh.from_edit_mesh(bpy.context.edit_object.data)
index_mesh(source)
assert any(warped(f) for f in source.faces)
assert any(e.calc_face_angle_signed() < 0 for e in source.edges)


def exercise(cls, index, amount, feature):
    bm = source.copy()
    try:
        index_mesh(bm)
        for elem in [*bm.faces, *bm.edges, *bm.verts]:
            elem.select = False
        target = getattr(bm, feature)[index]
        target.select_set(True)
        op = type('Harness', cls.__bases__[:-1], {
            k:v for k,v in vars(cls).items() if not k.startswith('_')})()
        op.distance = op.angle = op.depth = amount
        op.direction = 'D'
        op.parallel = False
        op.axis = (1,0,0)
        op.use_center = True
        op.apply_edit(bm)
        index_mesh(bm)
        validate(bm, {})
    finally:
        bm.free()


for cls in addon.classes:
    name = getattr(cls, 'bl_idname', '')
    if name.startswith(('mesh.ngon_translate','mesh.ngon_rotate','mesh.ngon_move_edge')):
        feature = 'edges' if 'edge' in name else 'faces'
        failures = []
        for index in range(len(getattr(source, feature))):
            for amount in (.02,-.02):
                try:
                    exercise(cls, index, amount, feature)
                except ValueError as exc:
                    failures.append((index, amount, str(exc)))
        assert not failures, (name, failures)
        print(name, 'passed')
    if name == 'mesh.ngon_slide_cut':
        for feature in ('verts','edges'):
            for index in range(len(getattr(source, feature))):
                exercise(cls, index, .02, feature)
        print("All vertex and edge cuts passed")
# Exercise real operators on the in-memory fixture without saving the file.
ops = bpy.ops.mesh
ops.select_all(action='DESELECT')
source.faces.active.select_set(True)
before = [v.co.copy() for v in source.verts]
ctx = SimpleNamespace(edit_object=bpy.context.edit_object,
                      area=SimpleNamespace(type='VIEW_3D', tag_redraw=lambda: None,
                                           header_text_set=lambda text: None),
                      window_manager=SimpleNamespace(modal_handler_add=lambda op: None))
for cls in (addon.operators.face_translate.FaceTranslate,
            addon.operators.face_rotate_topology.FaceTranslateTopology):
    tool = type("DragHarness", cls.__bases__[:-1],
                {k:v for k,v in vars(cls).items() if not k.startswith('_')})()
    assert tool.invoke(ctx, SimpleNamespace(ctrl=False, mouse_x=0)) == {'RUNNING_MODAL'}
    tool.modal(ctx, SimpleNamespace(type='MOUSEMOVE', mouse_x=8, shift=False))
    assert not tool.limited and before != [v.co for v in source.verts]
    tool.cancel(ctx)
    assert before == [v.co for v in source.verts]
    assert source.faces.active.select
normals = [f.normal.copy() for f in source.faces]
assert ops.ngon_make_planar() == {'FINISHED'}
index_mesh(source)
validate(source, {})
assert all(n.dot(f.normal) > .99999 for n, f in zip(normals, source.faces))
for op, params in [(ops.ngon_rotate_topology, dict(angle=.04)),
                   (ops.ngon_translate_topology, dict(distance=.03)),
                   (ops.ngon_rotate, dict(angle=-.02)),
                   (ops.ngon_translate, dict(distance=-.02))]:
    assert op(**params) == {'FINISHED'}
    index_mesh(source)
    validate(source, {})
print("Planarize and follow-up edits passed")
addon.unregister()
