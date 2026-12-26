"""Keep bent panels around a merged rim from folding through themselves."""
from mathutils import Vector
from .constraints import plane, warped
from .intersections import closest_intersection
from .panels import partition, split_panel


def fit_merge_boundary(bm, face, target, *, flex=False):
    rim = set(face.verts)
    neighbors = {f for v in rim for f in v.link_faces if f != face}
    bent = neighbors if flex else {f for f in neighbors if warped(f)}
    fixed = {f: plane(f) for f in neighbors if len(f.verts) > 3 and f not in bent}
    constraints = {v: [target, *(fixed[f] for f in v.link_faces if f in fixed)] for v in rim}
    positions = {v: Vector(closest_intersection(v.co, planes)) for v, planes in constraints.items()}
    # A rim can move past a corner of the neighboring panel. Let that
    # corner slide too, subject to the other panels that meet it.
    movable = set() if flex else {v for f in bent for v in f.verts} - rim
    for v in movable:
        constraints[v] = [plane(f) for f in v.link_faces if f not in bent and len(f.verts)>3]
        positions[v] = v.co.copy()
    panels = {f: [] for f in bent}
    original = {v: v.co.copy() for f in panels for v in f.verts}
    # Use the original tessellation. Re-tessellating after the edit can
    # conceal a reversal by choosing the other diagonal.
    triangles = []
    for tri in bm.calc_loop_triangles():
        vs = tuple(loop.vert for loop in tri)
        if tri[0].face in panels:
            panels[tri[0].face].append(vs)
        elif len(tri[0].face.verts) != 3 or tri[0].face == face:
            continue
        if not any(v in positions for v in vs):
            continue
        a,b,c = (v.co for v in vs)
        n = (b-a).cross(c-a)
        triangles.append((vs, n.normalized(), n.length))
    # Signed double area is linear in one corner. Move the least distance
    # along the allowed intersection to leave a small positive margin.
    for _ in range(80):
        changed = False
        for tri, normal, area in triangles:
            points = [positions.get(v, v.co) for v in tri]
            a,b,c = points
            deficit = .05 * area - normal.dot((b-a).cross(c-a))
            if deficit <= 1e-5 * area:
                continue
            options = []
            for i,v in enumerate(tri):
                if v not in positions:
                    continue
                gradient = (points[(i+1)%3]-points[i-1]).cross(normal)
                step = Vector(closest_intersection(gradient, [(p.normal, 0) for p in constraints[v]]))
                gain = gradient.dot(step)
                if gain > 1e-10:
                    options.append((gain, v, step))
            if not options:
                raise ValueError("No room to split a folded neighbor")
            total = sum(item[0] for item in options)
            for gain, v, step in options:
                positions[v] += step * (deficit * 1.05 / total)
            changed = True
        if not changed:
            break
    else:
        raise ValueError("Merge would fold a neighboring polygon")

    moved = {v for v in positions if (positions[v]-v.co).length > 1e-6}
    for v, co in positions.items():
        v.co = co
    co = {v: v.co for v in original}
    for f, parts in panels.items():
        if moved.isdisjoint(f.verts):
            continue
        f.normal_update()
        if not warped(f):
            continue
        parts = partition(list(f.verts), parts, co, moved, original=original)
        split_panel(bm, f, parts)


def relax_rim(bm, face, target):
    """Fit adjacent panels together, keeping all more distant planes fixed."""
    import numpy as np

    rim = set(face.verts)
    panels = sorted({f for v in rim for f in v.link_faces if f != face and len(f.verts) > 3},
                    key=lambda f: f.index)
    vertices = sorted({v for f in panels for v in f.verts} | rim, key=lambda v: v.index)
    # Bound the dense solve to a local neighborhood.
    if sum(len(f.verts) for f in panels) > 192 or len(vertices) > 128:
        raise ValueError('Too many constraints for a local merge fit')
    ids = {v: i for i, v in enumerate(vertices)}
    points = np.array([tuple(v.co) for v in vertices])
    allowed = np.tile(np.eye(3), (len(vertices), 1, 1))
    for i, v in enumerate(vertices):
        if v in rim:
            n = np.array(target.normal)
            points[i] += n * (target.offset - n @ points[i])
            allowed[i] -= np.outer(n, n)
        else:
            fixed = [tuple(f.normal) for f in v.link_faces if f not in panels and len(f.verts) > 3]
            if fixed:
                _, singular, axes = np.linalg.svd(fixed, full_matrices=False)
                basis = axes[singular > 1e-7]
                allowed[i] -= basis.T @ basis
    loops = [[ids[v] for v in f.verts] for f in panels]
    triangles = []
    for tri in bm.calc_loop_triangles():
        if tri[0].face == face or not all(l.vert in ids for l in tri):
            continue
        a,b,c = [l.vert.co for l in tri]
        n = (b-a).cross(c-a)
        triangles.append(([ids[l.vert] for l in tri], np.array(n.normalized()), n.length))
    for _ in range(60):
        rows, residuals = [], []
        for loop in loops:
            patch = points[loop]
            centered = patch - patch.mean(axis=0)
            u, _, axes = np.linalg.svd(centered, full_matrices=False)
            normal = axes[-1]
            # Discard translation and tilt of each panel from its
            # planarity residual. Only bending needs to be corrected.
            basis = np.column_stack((u[:, :2], np.ones(len(loop))/np.sqrt(len(loop))))
            project = np.eye(len(loop)) - basis @ basis.T
            jacobian = np.zeros((len(loop), len(vertices), 3))
            jacobian[:, loop, :] = project[:, :, None] * (allowed[loop] @ normal)
            rows.extend(jacobian.reshape(len(loop), -1))
            residuals.extend(centered @ normal)
        for tri, normal, area in triangles:
            a, b, c = points[tri]
            gap = np.cross(b-a, c-a) @ normal - area * .1
            if gap >= 0:
                continue
            row = np.zeros_like(points)
            for i, v in enumerate(tri):
                row[v] = allowed[v] @ np.cross(points[tri[(i+1)%3]]-points[tri[i-1]], normal)
            rows.append(row.ravel())
            residuals.append(gap)
        if not rows or max(map(abs, residuals)) < 1e-6:
            break
        J = np.asarray(rows)
        delta = (J.T @ np.linalg.solve(J @ J.T + .0001*np.eye(len(J)), residuals)).reshape(-1,3)
        points -= .65*np.einsum('ijk,ik->ij', allowed, delta)
    if not np.isfinite(points).all():
        raise ValueError('Unstable merge fit')
    for tri, normal, area in triangles:
        a, b, c = points[tri]
        if np.cross(b-a, c-a) @ normal <= 0:
            raise ValueError('Merge would fold a neighbor')
    for v, co in zip(vertices, points):
        v.co = co
