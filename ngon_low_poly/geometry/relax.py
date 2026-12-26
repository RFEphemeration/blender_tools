"""Planarity corrections with optional pinned vertices."""
from .constraints import warped


def tangent_projector(normals):
    """Project corrections into the directions shared by fixed planes."""
    import numpy as np

    if not normals:
        return np.eye(3)
    _, singular, axes = np.linalg.svd(normals, full_matrices=False)
    basis = axes[singular > 1e-7]
    return np.eye(3) - basis.T @ basis


def relax_planes(mesh, indices, preserve, pinned=()):
    """Alternate best-fit polygon planes and shared corner corrections."""
    import numpy as np

    selected = {mesh.faces[i] for i in indices}
    polygons = sorted((f for f in selected if len(f.verts) > 3), key=lambda f: f.index)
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
                allowed[i] = tangent_projector(fixed)
    groups = {}
    for loop in loops:
        groups.setdefault(len(loop), []).append(loop)
    batches = [np.asarray(group) for group in groups.values()]
    weights = np.bincount(np.concatenate(loops))[:, None]
    previous = points
    for step in range(400):
        # Accelerate long wavelength errors across subdivided panels.
        beta = step / (step + 3)
        sample = points + beta * (points - previous)
        delta = np.zeros_like(points)
        error = 0.0
        for batch in batches:
            patch = sample[batch]
            centered = patch - patch.mean(axis=1, keepdims=True)
            normals = np.linalg.svd(centered, full_matrices=False)[2][:, -1]
            residual = np.einsum('ijk,ik->ij', centered, normals)
            error = max(error, np.max(np.abs(residual)))
            np.add.at(delta, batch, -residual[:, :, None] * normals[:, None, :])
        if error < 5e-7:
            points = sample
            break
        correction = np.einsum('ijk,ik->ij', allowed, delta / weights)
        if np.max(np.abs(correction)) < 1e-12:
            break
        previous, points = points, sample + correction
    if not np.isfinite(points).all():
        raise ValueError("Unstable panel fit")
    for v, co in zip(vertices, points):
        v.co = co
    mesh.normal_update()
    if any(warped(f) for f in polygons):
        raise ValueError("Cannot flatten selection with these constraints" +
                         ("; turn off Preserve Neighbor Planes" if preserve else ""))
