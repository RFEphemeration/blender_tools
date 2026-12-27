"""Explicit plane fitting for one or several polygons."""
import bpy
from .common import ImmediateEdit
from ..geometry.constraints import fit, plane
from ..geometry.relax import relax_planes
from ..geometry.topology import commit


def planarize(mesh, indices, preserve):
    targets = {mesh.faces[i]: plane(mesh.faces[i]) for i in indices}
    if preserve:
        fit(targets)
        return
    from ..geometry.intersections import closest_intersection
    for v in {v for f in targets for v in f.verts}:
        constraints = [targets[f] for f in v.link_faces if f in targets]
        v.co = closest_intersection(v.co, constraints)


class ConnectCorners(ImmediateEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_connect"
    bl_label = "Split Face Between Vertices"

    def apply_edit(self, bm):
        import bmesh
        from mathutils.geometry import intersect_point_line
        from ..geometry.constraints import warped
        from ..geometry.limits import CONTACT

        def split(mesh):
            selected = [v for v in mesh.verts if v.select]
            if len(selected) != 2 or mesh.edges.get(selected):
                raise ValueError("Select two nonadjacent corners")
            a, b = selected
            common = set(a.link_faces).intersection(b.link_faces)
            if len(common) != 1:
                raise ValueError("Select corners of one polygon")
            face, = common
            if warped(face):
                raise ValueError("Make the face planar before splitting it")
            for v in face.verts:
                if v not in selected:
                    point, t = intersect_point_line(v.co, a.co, b.co)
                    if 0 < t < 1 and (point-v.co).length < CONTACT:
                        raise ValueError("Diagonal passes through another corner")
            normal = face.normal.copy()
            bmesh.utils.face_split(face, a, b)
            edge = mesh.edges.get(selected)
            if not edge or len(edge.link_faces) != 2:
                raise ValueError("Cannot split this polygon")
            for part in edge.link_faces:
                part.normal_update()
                if part.normal.dot(normal) < .99999:
                    raise ValueError("Diagonal leaves the polygon")
            edge.select_set(True)
            mesh.select_history.add(edge)

        commit(bm, split)


class MakePlanar(ImmediateEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_make_planar"
    bl_label = "Make Faces Planar"
    bl_description = "Flatten selected polygons, adjusting conflicting selected planes together"

    preserve: bpy.props.BoolProperty(
        name="Preserve Neighbor Planes", default=True,
        description="Also constrain adjacent faces, including connected twisted polygons")

    def invoke(self, context, event):
        # Expose the constraint even when the default fit cannot succeed.
        from .common import MeshEdit
        if not event.ctrl and self.execute(context) == {'FINISHED'}:
            return {'FINISHED'}
        return MeshEdit.invoke(self, context, event)

    def execute(self, context):
        from .common import MeshEdit
        return MeshEdit.execute(self, context)

    def apply_edit(self, bm):
        indices = [f.index for f in bm.faces if f.select]
        if not indices:
            raise ValueError("Select at least one face")
        check = None if self.preserve else set(indices)
        try:
            commit(bm, lambda trial: planarize(trial, indices, self.preserve),
                   planar_indices=check)
        except ValueError:
            commit(bm, lambda trial: relax_planes(trial, indices, self.preserve),
                   planar_indices=check)
