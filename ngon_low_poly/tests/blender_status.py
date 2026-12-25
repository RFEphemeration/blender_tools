"""Exercise status refresh with and without topology changes."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.ui import status

addon.register()
obj = bpy.context.active_object
mesh = obj.data
assert status.counts(mesh) == (6, 0)
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(mesh)


def check(expected):
    bm.normal_update()
    bmesh.update_edit_mesh(mesh)
    bpy.context.view_layer.update()
    actual = status.counts(mesh)
    assert actual == expected, (actual, expected)


check((6, 0))
v = next(iter(bm.verts))
v.co.z += .3
check((6, 1))
v.co.z -= .3
check((6, 0))
bmesh.ops.triangulate(bm, faces=list(bm.faces))
check((6, 0))
for f in bm.faces:
    if f.normal.z > .99:
        f.hide_set(True)
check((5, 0))
labels = []
status.draw(NS(layout=NS(label=lambda text: labels.append(text))), bpy.context)
assert labels == ["Normals: 5  |  Non-planar: 0"]
addon.unregister()
assert all(callback not in group for group, callback in status.callbacks)
print("Status tests passed")
