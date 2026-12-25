"""Active mesh statistics next to Blender's status information."""
from math import radians

import bmesh
import bpy
from bpy.app.handlers import persistent

from ..geometry.constraints import warped
from ..simplification.normal_clustering import direction_count


_cached = {}


def counts(mesh):
    key = (mesh.session_uid, mesh.is_editmode)
    if key not in _cached:
        edit = mesh.is_editmode
        bm = bmesh.from_edit_mesh(mesh) if edit else bmesh.new()
        try:
            if not edit:
                bm.from_mesh(mesh)
                bm.normal_update()
            faces = [f for f in bm.faces if not f.hide and f.normal.length_squared > 1e-16]
            directions = direction_count(faces, radians(.1)) if faces else 0
            _cached.clear()
            _cached[key] = directions, sum(warped(f) for f in faces)
        finally:
            if not edit:
                bm.free()
    return _cached[key]


@persistent
def invalidate(scene, depsgraph):
    if not _cached:
        return
    for update in depsgraph.updates:
        if not update.is_updated_geometry:
            continue
        data = update.id
        if isinstance(data, bpy.types.Object):
            data = data.data
        if isinstance(data, bpy.types.Mesh) and data.original.session_uid == next(iter(_cached))[0]:
            _cached.clear()
            break


@persistent
def clear(*args):
    _cached.clear()


def draw(self, context):
    obj = context.active_object
    if obj and obj.type == 'MESH' and context.mode in {'EDIT_MESH', 'OBJECT'}:
        directions, bent = counts(obj.data)
        self.layout.label(text=f"Normals: {directions:,}  |  Non-planar: {bent:,}")


handlers = bpy.app.handlers
callbacks = ((handlers.depsgraph_update_post, invalidate),
             (handlers.undo_post, clear), (handlers.redo_post, clear),
             (handlers.load_post, clear))


def register():
    for group, callback in callbacks:
        group.append(callback)
    bpy.types.STATUSBAR_HT_header.append(draw)


def unregister():
    bpy.types.STATUSBAR_HT_header.remove(draw)
    for group, callback in callbacks:
        group.remove(callback)
    clear()
