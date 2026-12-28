"""Single simultaneous plane fit for selected faces and their stationary boundary."""
from mathutils import Vector
from ..geometry.constraints import plane, rim_moves, warped_supports, check_warp
from ..geometry.intersections import closest_intersection
from ..geometry.limits import rotation_limit
from ..geometry.planes import Plane
from ..geometry.topology import commit, validate_patch
from ..geometry.solid import ConvexSolid
from ..geometry.limits import panel_width, check_width
import bpy
from .island_preview import TransformSession


class RegionSession(TransformSession):
    resolution = 'FIXED'

    def select_result(self, faces):
        for i in self.moving:
            faces[i].select_set(True)
        self.bm.faces.active = faces[0]


class FixedRegion:
    def __init__(self, bm, faces, adaptive):
        self.bm = bm
        self.faces = faces
        self.adaptive = adaptive
        self.original = {v: v.co.copy() for f in faces for v in f.verts}
        self.edges = {e for v in self.original for e in v.link_edges}
        self.supports = {f: plane(f) for v in self.original for f in v.link_faces}
        self.soft = warped_supports(self.supports.keys() - set(faces))
        self.limit = rotation_limit(*faces)
        self.sessions = []
        self.minimum = bpy.context.window_manager.ngon_min_width if adaptive else 0.
        self.widths = {f: panel_width(f) for f in self.supports} if self.minimum else {}

    def restore(self):
        for session in reversed(self.sessions):
            session.restore()
        self.sessions.clear()
        for v, co in self.original.items():
            v.co = co
        for f in self.supports:
            f.normal_update()

    def apply(self, positions, matrix=None, *, preview=False):
        targets = self.supports.copy()
        for f in self.faces:
            normal = Vector(self.supports[f].normal)
            if matrix is not None:
                normal = matrix @ normal
            center = sum((positions[v] for v in f.verts), Vector()) / len(f.verts)
            targets[f] = Plane.through(normal, center)
        try:
            if self.soft:
                moves = rim_moves({f:targets[f] for f in self.faces}, self.soft, seeds=positions)
                check_warp(self.soft, moves)
            else:
                moves = {v: Vector(closest_intersection(seed, [targets[f] for f in v.link_faces]))
                         for v, seed in positions.items()}
        except ValueError:
            if not self.adaptive:
                raise
            return self.split(positions, targets, preview)
        if any((p-self.original[v]).length > self.limit for v,p in moves.items()):
            raise ValueError("Region exceeds corner travel limit")
        if preview:
            try:
                for v, p in moves.items():
                    v.co = p
                for f in targets:
                    f.normal_update()
                validate_patch(self.edges, targets, {f:Vector(t.normal) for f,t in targets.items()},
                               retained_warp=self.soft)
                for f, width in self.widths.items():
                    check_width(f, self.minimum, width)
            except ValueError:
                self.restore()
                raise
            return
        coords = {v.index: p for v,p in moves.items()}
        widths = {f.index: width for f, width in self.widths.items()}
        def edit(mesh):
            for i, p in coords.items():
                mesh.verts[i].co = p
            for i, width in widths.items():
                mesh.faces[i].normal_update()
                check_width(mesh.faces[i], self.minimum, width)
        commit(self.bm, edit, allow_existing_warp=bool(self.soft), target_normals={f.index:Vector(targets[f].normal) for f in self.faces})

    def split(self, positions, targets, preview):
        # Stage every affected island before committing any of them.
        pending = set(self.faces)
        active = self.bm.faces.active
        try:
            while pending:
                seed = active if active in pending else min(pending, key=lambda f:f.index)
                session = RegionSession(self.bm, seed)
                selected = pending.intersection(session.faces)
                pending -= selected
                session.moving = {session.layout.face_ids[f] for f in selected}
                planes = dict(session.planes)
                planes.update({f: targets[f] for f in selected})
                region = {v:positions[v] for f in selected for v in f.verts}
                if session.convex:
                    # Use the same half-space construction as single-face G/R.
                    # On large islands restrict pairs to local fans and existing creases.
                    fixed = [planes[f] for f in session.faces[1:]]
                    pairs = None
                    if len(fixed) > 64:
                        from itertools import combinations
                        nearby = {frozenset(pair) for v in region for pair in combinations(v.link_faces, 2)}
                        nearby.update(session.edge_sources)
                        pairs = [tuple(planes[g] for g in pair) for pair in nearby
                                 if seed not in pair and len(pair) == 2]
                    points, loops = ConvexSolid(fixed, pairs=pairs).cut(planes[seed])
                else:
                    points, loops = session.layout.rebuild(planes, planes[seed], region=region)
                if not session.moving.issubset(loops):
                    raise ValueError("A selected plane disappeared")
                session.check_travel(points, self.limit)
                result = session.build(points, loops, planes[seed],
                                       {i: planes[session.faces[i]] for i in session.moving})
                if not self.sessions:
                    first = result[1][0]
                self.sessions.append(session)
                session.show(result)
            self.bm.faces.active = first
        except Exception:
            self.restore()
            raise
        if not preview:
            for session in self.sessions:
                session.finish()
            self.sessions.clear()
