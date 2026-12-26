"""Transfer a complete BMesh, including UVs and custom data, without index replay."""
import bpy
import bmesh
from .topology import index_mesh


def replace_mesh(destination, source):
    temp = bpy.data.meshes.new("Planar preview")
    try:
        index_mesh(source)
        active = source.faces.active
        source.to_mesh(temp)
        # clear() also clears BMesh's selection mode, even in Edit Mode.
        modes = destination.select_mode
        destination.clear()
        destination.from_mesh(temp)
        if modes:
            destination.select_mode = modes
        index_mesh(destination)
        if active is not None:
            destination.faces.active = destination.faces[active.index]
        destination.select_history.clear()
        for item in source.select_history:
            seq = (destination.verts if isinstance(item, bmesh.types.BMVert) else
                   destination.edges if isinstance(item, bmesh.types.BMEdge) else destination.faces)
            if item.select:
                destination.select_history.add(seq[item.index])
    finally:
        bpy.data.meshes.remove(temp)
