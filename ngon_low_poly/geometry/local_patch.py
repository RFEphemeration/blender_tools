"""Local endpoint edits that preserve unrelated panels."""
from mathutils.geometry import normal
from .panels import partition, flat, tessellate
from .planes import Plane
from .replacement import Replacement


class LocalPatch:
    """Cache the original tessellation across multiple drag samples."""

    def __init__(self, bm, faces, verts, planes, warped):
        self.bm = bm
        self.faces = faces
        self.verts = verts
        self.planes = planes
        self.warped = warped
        self.triangles = None

    def propose(self, moves, collapse=None):
        """Split only panels that would otherwise warp at a moved endpoint."""
        collapse = collapse or {}
        verts = [v for v in self.verts if v not in collapse]
        ids = {v: i for i, v in enumerate(verts)}
        points = [moves.get(v, v.co) for v in verts]
        co = dict(zip(verts, points))
        for v, dest in collapse.items():
            ids[v] = ids[dest]
            co[v] = co[dest]
        moving = set(moves)
        moving.update(collapse)
        loops = {i: [ids[v] for v in f.verts] for i, f in enumerate(self.faces)}
        overrides = {}
        for i, face in enumerate(self.faces):
            if moving.isdisjoint(face.verts):
                continue
            ring = list(face.verts)
            if len(ring) > 3:
                if self.triangles is None:
                    self.triangles = tessellate(self.bm, self.faces)
                triangles = self.triangles[face]
            else:
                triangles = [ring]
            for tri in triangles:
                if len({ids[v] for v in tri}) < 3:
                    continue
                a, b, c = (co[v] for v in tri)
                x, y, z = (v.co for v in tri)
                if (b-a).cross(c-a).dot((y-x).cross(z-x)) <= 0:
                    raise ValueError("Triangle flipped")
            if any(v in collapse and collapse[v] in ring for v in ring):
                parts = [tri for tri in triangles if len({ids[v] for v in tri}) == 3]
                del loops[i]
            else:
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
        supports = {i: self.planes[f] for i, f in enumerate(self.faces) if i in loops}
        supports.update(overrides)
        changed = {k for k, plane in overrides.items() if plane is not None}
        return Replacement(points, loops, supports, changed)
