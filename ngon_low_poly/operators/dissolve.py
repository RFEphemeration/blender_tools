"""Dissolve a crease or a vertex fan onto one plane."""
import bpy
import bmesh
from mathutils import Vector
from .common import ImmediateEdit
from ..geometry.planes import Plane
from ..geometry.topology import commit, merge, fit_region
from ..geometry.constraints import plane


def dissolve_vertex(bm, index, active_index=None, strict=False):
    vertex = bm.verts[index]
    if not vertex.link_faces or not all(e.is_manifold for e in vertex.link_edges):
        raise ValueError("Select one interior vertex")
    region = set(vertex.link_faces)
    boundary = {v for f in region for v in f.verts} - {vertex}
    if active_index is None:
        normal = sum((f.normal for f in region), Vector())
        center = sum((v.co for v in boundary), Vector()) / len(boundary)
        target = Plane.through(normal, center)
    else:
        active = bm.faces[active_index]
        if active not in region:
            raise ValueError("Make an incident face active")
        target = plane(active)
    bmesh.ops.dissolve_verts(bm, verts=[vertex], use_face_split=False, use_boundary_tear=False)
    result = next((f for f in next(iter(boundary)).link_faces if set(f.verts) == boundary), None)
    if result is None:
        raise ValueError("Vertex does not bound a single polygon")
    fit_region({result}, target, strict)
    return result


class Dissolve(ImmediateEdit):
    mode: bpy.props.EnumProperty(name="Normal", items=[
        ('AVERAGE', "Average", ""), ('ACTIVE', "Active Face", "")])
    strict: bpy.props.BoolProperty(name="Lock Neighbor Normals", default=False)

    def apply_edit(self, bm):
        elements = bm.verts if self.vertex else bm.edges
        selection = [elem for elem in elements if elem.select]
        if len(selection) != 1:
            raise ValueError("Select exactly one vertex" if self.vertex else "Select exactly one edge")
        item = selection[0]
        active = bm.faces.active
        if self.mode == 'ACTIVE' and active not in item.link_faces:
            raise ValueError("Make an incident face active")
        if self.vertex:
            index = item.index
            ref = active.index if self.mode == 'ACTIVE' else None
            def edit(mesh):
                return dissolve_vertex(mesh, index, ref, self.strict)
        else:
            if not item.is_manifold:
                raise ValueError("Select an edge between two faces")
            a, b = item.link_faces
            if b == active:
                a, b = b, a
            i, j = a.index, b.index
            def edit(mesh):
                return merge(mesh, i, j, self.mode == 'AVERAGE', self.strict)

        def apply(mesh):
            face = edit(mesh)
            face.select_set(True)
            mesh.faces.active = face
        commit(bm, apply)


class DissolveVertex(Dissolve, bpy.types.Operator):
    bl_idname = "mesh.ngon_dissolve_vertex"
    bl_label = "Dissolve Vertex to Plane"
    vertex = True


class DissolveEdge(Dissolve, bpy.types.Operator):
    bl_idname = "mesh.ngon_dissolve_edge"
    bl_label = "Dissolve Edge to Plane"
    vertex = False
