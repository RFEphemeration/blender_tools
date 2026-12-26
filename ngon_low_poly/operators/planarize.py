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


class MakePlanar(ImmediateEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_make_planar"
    bl_label = "Make Faces Planar"
    bl_description = "Flatten selected polygons, adjusting conflicting selected planes together"

    preserve: bpy.props.BoolProperty(
        name="Preserve Neighbor Planes", default=True,
        description="Also constrain adjacent faces, including connected twisted polygons")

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
