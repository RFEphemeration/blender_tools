"""Keep bent panels around a merged rim from folding through themselves."""
from mathutils import Vector
from .constraints import plane, warped
from .relax import tangent_projector
from .intersections import closest_intersection
from .panels import split_bent_panels


def fit_merge_boundary(bm, face, target, *, flex=False, keep_stationary=False):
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
    prewarped = {f for f in bent if warped(f)} if keep_stationary else set()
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
    split_bent_panels(bm, panels, moved, original, keep_warped=prewarped)


def translate_panels(face, target):
    """Fit local plane offsets without tilting the adjacent planar panels."""
    import numpy as np
    rim = set(face.verts)
    panels = sorted({f for v in rim for f in v.link_faces if f != face}, key=lambda f: f.index)
    verts = sorted({v for f in panels for v in f.verts} | rim, key=lambda v: v.index)
    if len(verts) > 64 or len(panels) > 64:
        raise ValueError("No compact planar neighborhood")
    ids = {v:i for i,v in enumerate(verts)}
    points = np.array([tuple(v.co) for v in verts])
    rows, rhs = [], []
    for v in verts:
        i = ids[v]
        for f in v.link_faces:
            n = np.array(target.normal if f == face else tuple(f.normal))
            row = np.zeros_like(points)
            row[i] = n
            if f == face:
                rhs.append(target.offset - n @ points[i])
            elif f in panels:
                j = ids[f.verts[0]]
                if j == i:
                    continue
                row[j] = -n
                # Retain relative heights on already warped neighbors.
                rhs.append(0.)
            else:
                rhs.append(0.)
            rows.append(row.ravel())
    matrix = np.asarray(rows)
    delta = np.linalg.lstsq(matrix, rhs, rcond=1e-6)[0]
    if np.max(np.abs(matrix @ delta - rhs)) > 1e-6:
        raise ValueError("Neighbor normals conflict")
    for v, p in zip(verts, points + delta.reshape(-1, 3)):
        v.co = p


def relax_rim(bm, face, target, *, partial=False, seed=None, common_plane=False):
    moves, tolerances = rim_positions(bm, face, target, partial=partial, seed=seed, common_plane=common_plane)
    if common_plane:
        limit = .05 * max(e.calc_length() for e in face.edges)
        if any((co-v.co).length > limit for v,co in moves.items()):
            raise ValueError("Common-plane fit exceeds local travel")
    for v, co in moves.items():
        v.co = co
    for panel, bound in tolerances.items():
        panel.normal_update()
        center = panel.calc_center_median()
        if any(abs(panel.normal.dot(v.co-center)) > bound + 1e-5 for v in panel.verts):
            raise ValueError("Neighbor warp increased")


def rim_positions(bm, face, target, *, partial=False, seed=None, common_plane=False):
    """Fit adjacent panels together, keeping all more distant planes fixed."""
    import numpy as np

    rim = set(face.verts)
    panels = sorted({f for v in rim for f in v.link_faces if f != face and len(f.verts) > 3},
                    key=lambda f: f.index)
    if common_plane:
        # Three noncollinear shared points determine the neighbor's plane.
        # Fitting only the rim can instead drive an almost parallel panel
        # toward a distant intersection. Include one ring, never flood.
        from .limits import PLANAR
        n = Vector(target.normal)
        span = max(e.calc_length() for e in face.edges)
        for panel in panels:
            shared = set(face.verts).intersection(panel.verts)
            if len(shared) < 3 or panel.normal.dot(n) < .99998:
                continue
            if max(abs(n.dot(v.co)-target.offset) for v in panel.verts) > max(PLANAR, .01*span):
                continue
            a = min(shared, key=lambda v:v.index)
            b = max(shared, key=lambda v:(v.co-a.co).length_squared)
            line = (b.co-a.co).normalized()
            if any(line.cross(v.co-a.co).length > PLANAR for v in shared):
                rim.update(panel.verts)
        if len(rim) == len(face.verts):
            raise ValueError("No nearly aligned neighbor sharing a bent rim")
        panels = sorted({f for v in rim for f in v.link_faces if f != face and len(f.verts) > 3},
                        key=lambda f: f.index)
    vertices = sorted({v for f in panels for v in f.verts} | rim, key=lambda v: v.index)
    # Bound the dense solve to a local neighborhood.
    if sum(len(f.verts) for f in panels) > 192 or len(vertices) > 128:
        raise ValueError('Too many constraints for a local merge fit')
    ids = {v: i for i, v in enumerate(vertices)}
    points = np.array([tuple(v.co) for v in vertices])
    # On a pre-warped mesh, straightening every neighboring n-gon may
    # invert a small feature. Require improvement within its existing warp.
    tolerances = {}
    if partial:
        for f in panels:
            if warped(f):
                center = f.calc_center_median()
                tolerances[f] = max(abs(f.normal.dot(v.co-center)) for v in f.verts)
    allowed = np.tile(np.eye(3), (len(vertices), 1, 1))
    for i, v in enumerate(vertices):
        if v in rim:
            if seed and v in seed:
                points[i] = seed[v]
            n = np.array(target.normal)
            points[i] += n * (target.offset - n @ points[i])
            allowed[i] -= np.outer(n, n)
        else:
            fixed = [tuple(f.normal) for f in v.link_faces if f not in panels and len(f.verts) > 3]
            if fixed:
                allowed[i] = tangent_projector(fixed)
    loops = [[ids[v] for v in f.verts] for f in panels]
    triangles = []
    for tri in bm.calc_loop_triangles():
        if tri[0].face == face or not all(l.vert in ids for l in tri):
            continue
        a,b,c = [l.vert.co for l in tri]
        n = (b-a).cross(c-a)
        triangles.append(([ids[l.vert] for l in tri], np.array(n.normalized()), n.length))
    if triangles:
        indices = np.array([t[0] for t in triangles])
        normals = np.array([t[1] for t in triangles])
        areas = np.array([t[2] for t in triangles])

        def signed_areas():
            a, b, c = points[indices].transpose(1,0,2)
            return np.einsum('ij,ij->i', np.cross(b-a,c-a), normals)

    for _ in range(60):
        rows, residuals = [], []
        for panel, loop in zip(panels, loops):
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
            error = centered @ normal
            margin = .45*tolerances.get(panel, 0)
            residuals.extend(error - np.clip(error, -margin, margin) if margin else error)
        gaps = signed_areas() - .1*areas if triangles else ()
        for index in np.flatnonzero(np.asarray(gaps) < 0):
            tri, normal, area = triangles[index]
            gap = gaps[index]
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
    if triangles and np.any(signed_areas() <= 0):
        raise ValueError('Merge would fold a neighbor')
    return {v: Vector(co) for v, co in zip(vertices, points)}, tolerances
