import bmesh
from ..geometry.topology import commit, index_mesh


class MeshEdit:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and len(context.objects_in_mode) == 1

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        mesh = context.edit_object.data
        bm = bmesh.from_edit_mesh(mesh)
        index_mesh(bm)
        try:
            check_mesh(mesh, bm)
            self.apply_edit(bm)
        except (ValueError, RuntimeError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        bmesh.update_edit_mesh(mesh, loop_triangles=True, destructive=True)
        return {'FINISHED'}


def check_mesh(mesh, bm):
    if mesh.shape_keys:
        raise ValueError("Shape keys are unsupported")
    if any(v.hide for v in bm.verts):
        raise ValueError("Reveal hidden geometry first")


def selected(bm, count):
    faces = [f for f in bm.faces if f.select]
    if len(faces) != count:
        raise ValueError(f"Select exactly {count} face(s)")
    return faces


def corner(bm):
    verts = [v for v in bm.verts if v.select]
    face = bm.faces.active
    if len(verts) != 1 or face is None or face not in verts[0].link_faces:
        raise ValueError("Make a face active, then select only one of its vertices")
    return face.index, verts[0].index


def change_plane(bm, face, target, max_travel=None):
    from ..geometry.constraints import fit
    index = face.index
    commit(bm, lambda mesh: fit({mesh.faces[index]: target}, max_travel=max_travel))
