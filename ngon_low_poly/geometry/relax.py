"""Planarity corrections with optional pinned vertices."""
from .constraints import warped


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
