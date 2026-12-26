import bpy
from ..geometry.panels import split_bent_panels, tessellate
from .common import MeshEdit, corner
from ..geometry.constraints import plane, fit
from ..geometry.topology import commit


def slide(mesh, face, vertex, distance):
    original = {v: v.co.copy() for v in face.verts}
    triangles = tessellate(mesh, [face]) if len(face.verts) > 3 else {}
    fit({face: plane(face).translated(distance)}, [vertex])
    split_bent_panels(mesh, triangles, {vertex}, original)


class VertexSlide(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.move_keep_normals"
    bl_label = "Slide Corner Along Neighbor Planes"

    distance: bpy.props.FloatProperty(name="Normal Offset", default=0.1, subtype='DISTANCE')

    def prepare_preview(self, bm):
        corner(bm)

    def apply_edit(self, bm):
        i, j = corner(bm)
        commit(bm, lambda m: slide(m, m.faces[i], m.verts[j], self.distance))
