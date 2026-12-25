"""Run in background Blender with the development junction installed."""
from pathlib import Path
import addon_utils
import bpy

name = "ngon_low_poly"
addon = addon_utils.enable(name, default_set=True)
assert addon is not None
print("Loaded from", addon.__file__)
assert Path(addon.__file__).resolve().parent == Path(__file__).resolve().parents[1]
for _ in range(2):
    old_plane = addon.geometry.planes.Plane
    old_operator = addon.classes[0]
    bpy.utils.load_scripts(reload_scripts=True)
    assert addon_utils.check(name) == (True, True)
    assert addon.geometry.planes.Plane is not old_plane
    assert addon.classes[0] is not old_operator
    assert addon.classes[0].is_registered
    assert addon.geometry.constraints.Plane is addon.geometry.planes.Plane
print("Development reload passed")
