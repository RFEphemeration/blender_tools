import bpy
import bmesh
from .common import MeshEdit, corner
from .vertex_slide import slide
from ..geometry.topology import commit
from ..geometry.grab import weld_selection
from ..geometry.limits import PLANAR


def rip(mesh, i, j, distance):
    face, vertex = mesh.faces[i], mesh.verts[j]
    external = [e for e in vertex.link_edges if e not in face.edges]
    if len(external) < 2 or not all(e.is_manifold for e in vertex.link_edges):
        raise ValueError("Rip needs a closed corner with four or more edges")
    # Insert a stationary corner on the external edges. Welding the copies
    # leaves a single new edge along which the original corner can slide.
    copies = [bmesh.utils.edge_split(e, vertex, 0.0)[1] for e in external]
    bmesh.ops.pointmerge(mesh, verts=copies, merge_co=vertex.co.copy())
    mesh.normal_update()
    slide(mesh, face, vertex, distance)


class VertexRipMerge(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.vertex_rip_merge_keep_normals"
    bl_label = "Rip or Merge Corner"

    mode: bpy.props.EnumProperty(name="Operation", items=[
        ('RIP', "Rip", ""), ('MERGE', "Merge to Active Vertex", "")])
    distance: bpy.props.FloatProperty(name="Normal Offset", default=0.1, subtype='DISTANCE')

    def apply_edit(self, bm):
        if self.mode == 'RIP':
            i, j = corner(bm)
            commit(bm, lambda m: rip(m, i, j, self.distance))
        else:
            verts = [v for v in bm.verts if v.select]
            active = bm.select_history.active
            if len(verts) != 2 or active not in verts or not bm.edges.get(verts):
                raise ValueError("Select two adjacent vertices, destination last")
            verts.remove(active)
            i, j = verts[0].index, active.index

            def weld(mesh):
                source, dest = mesh.verts[i], mesh.verts[j]
                changed = [f for f in source.link_faces if dest not in f.verts
                           and abs((dest.co-source.co).dot(f.normal)) > PLANAR]
                if len(changed) > 1:
                    raise ValueError("Merge would change multiple face planes")
                weld_selection(mesh, {source: dest})

            commit(bm, weld)
