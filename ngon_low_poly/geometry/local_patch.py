"""Local endpoint edits that preserve unrelated panels."""
from mathutils.geometry import normal
from .panels import check_triangle, checked_tessellation, partition, flat, rejoin, tessellate
from .planes import Plane
from .constraints import panel_fit
from .limits import PLANAR
from .replacement import Replacement


class LocalPatch:
    """Cache the original tessellation across multiple drag samples."""

    def __init__(self, bm, layout, planes, warped):
        self.bm = bm
        self.layout = layout
        self.supports = {i: planes[f] for i, f in enumerate(layout.faces)}
        self.warped = warped
        self.triangles = None

    def propose(self, moves, collapse=None, *, fitted_cap=None, soft=None):
        """Split only panels that would otherwise warp at a moved endpoint."""
        collapse = collapse or {}
        moving = set(moves).union(collapse)
        layout = self.layout
        if collapse:
            # Welding renumbers the surviving vertices and every ring.
            survivors = [v for v in layout.ids if v not in collapse]
            ids = {v: i for i, v in enumerate(survivors)}
            points = [moves.get(v, v.co) for v in survivors]
            for v, dest in collapse.items():
                ids[v] = ids[dest]
            loops = {i: [ids[v] for v in f.verts] for i, f in enumerate(layout.faces)}
        else:
            ids = layout.ids
            points = layout.points.copy()
            for v, point in moves.items():
                points[ids[v]] = point
            # Immutable source rings are replaced only on incident faces.
            loops = layout.rings.copy()
        supports = self.supports.copy()
        overrides = {}
        retained = set()
        incident = {layout.face_ids[f] for v in moving for f in v.link_faces}
        for i in sorted(incident):
            face = layout.faces[i]
            if i == 0 and fitted_cap is not None and not collapse:
                # A planar cap can change concavity across an internal
                # tessellation diagonal. Validate its actual boundary and
                # requested normal instead of freezing the old triangles.
                overrides[i] = fitted_cap
                continue
            ring = list(face.verts)
            co = {v: points[ids[v]] if v in moving else v.co for v in ring}
            if len(ring) > 3:
                if self.triangles is None:
                    self.triangles = tessellate(self.bm, layout.faces)
                triangles = self.triangles[face]
            else:
                triangles = [ring]
            if any(v in collapse and collapse[v] in ring for v in ring):
                parts = [tri for tri in triangles if len({ids[v] for v in tri}) == 3]
                for tri in parts:
                    check_triangle(tri, None, co)
                # Resolve both aliases of the welded endpoint before
                # matching shared diagonals on the surviving fragments.
                co.update({collapse[v]: co[v] for v in ring if v in collapse})
                parts = rejoin([[collapse.get(v, v) for v in tri] for tri in parts], co)
                del loops[i]
                del supports[i]
            else:
                triangles = checked_tessellation(face, triangles, {v: v.co for v in ring}, co)
                if soft and face in soft:
                    fitted = panel_fit(co[v] for v in ring)
                    if fitted.deviation <= soft[face].deviation + PLANAR:
                        overrides[i] = fitted.plane
                        retained.add(i)
                        continue
                parts = partition(ring, triangles, co, moving, keep_stationary=face in self.warped)
            # Keep selection on the piece that owns the moved edge.
            parts.sort(key=lambda piece: not moving.issubset(piece))
            for part, piece in enumerate(parts):
                key = i if not part else (i, part)
                loops[key] = [ids[v] for v in piece]
                if moving.isdisjoint(piece) and not flat(piece, co):
                    overrides[key] = None  # pre-existing warped portion, copied in place
                else:
                    overrides[key] = Plane.through(normal([co[v] for v in piece]), co[piece[0]])
        # Unchanged polygons keep their existing warp. Only new or moved
        # planar parts need full validation, including self-crossing checks.
        supports.update(overrides)
        changed = {k for k, plane in overrides.items() if plane is not None}
        return Replacement(points, loops, supports, changed, frozenset(retained))
