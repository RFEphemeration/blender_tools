"""Transfer a complete BMesh, including UVs and custom data, without index replay."""
import bpy
from .topology import index_mesh


def replace_mesh(destination, source):
    temp = bpy.data.meshes.new("Planar preview")
    try:
        index_mesh(source)
        active = source.faces.active
        source.to_mesh(temp)
        destination.clear()
        destination.from_mesh(temp)
        index_mesh(destination)
        if active is not None:
            destination.faces.active = destination.faces[active.index]
    finally:
        bpy.data.meshes.remove(temp)
