"""Explicit plane fitting for one or several polygons."""
import bpy
from .common import ImmediateEdit
from ..geometry.constraints import fit, plane, warped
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


def relax_planes(mesh, indices, preserve, pinned=()):
    """Alternate best-fit polygon planes and shared corner corrections."""
    import numpy as np

    selected = {mesh.faces[i] for i in indices}
    polygons = [f for f in selected if len(f.verts) > 3]
    vertices = sorted({v for f in polygons for v in f.verts}, key=lambda v: v.index)
    if not vertices:
        return
    ids = {v: i for i, v in enumerate(vertices)}
    loops = [[ids[v] for v in f.verts] for f in polygons]
    points = np.array([tuple(v.co) for v in vertices], dtype=float)
    # Preserve the original planes of unselected neighbors by restricting
    # each correction to the null space of their normals.
    allowed = np.tile(np.eye(3), (len(points), 1, 1))
    if preserve:
        for i, v in enumerate(vertices):
            if v in pinned:
                allowed[i] = 0
                continue
            fixed = [tuple(f.normal) for f in v.link_faces if f not in selected
                     and (not pinned or len(f.verts) > 3)]
            if fixed:
                _, singular, axes = np.linalg.svd(fixed, full_matrices=False)
                basis = axes[singular > 1e-7]
                allowed[i] -= basis.T @ basis
    weights = np.bincount(np.concatenate(loops))[:, None]
    for _ in range(200):
        delta = np.zeros_like(points)
        error = 0.0
        for loop in loops:
            patch = points[loop]
            centered = patch - patch.mean(axis=0)
            normal = np.linalg.svd(centered, full_matrices=False)[2][-1]
            residual = centered @ normal
            error = max(error, np.max(np.abs(residual)))
            delta[loop] -= residual[:, None] * normal
        if error < 5e-7:
            break
        points += np.einsum('ijk,ik->ij', allowed, delta / weights)
    for v, co in zip(vertices, points):
        v.co = co
    mesh.normal_update()
    if any(warped(f) for f in polygons):
        raise ValueError("Cannot flatten selection with these constraints" +
                         ("; turn off Preserve Neighbor Planes" if preserve else ""))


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
