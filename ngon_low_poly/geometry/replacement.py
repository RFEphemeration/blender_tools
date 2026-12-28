"""Common boundary between island solvers and reversible BMesh previews.

Loop keys are source face indices, or (index, fragment) for split faces.
Cuts reserve negative indices for new surfaces. A solver can prepare a
replacement without adding anything to the live mesh.
"""
from dataclasses import dataclass

import bmesh
from .intersections import closest_intersection
from .planes import dot
from .topology import validate_patch


def source_index(key):
    return key[0] if isinstance(key, tuple) else key


def discard(bm, verts):
    if verts:
        bmesh.ops.delete(bm, geom=list(verts), context='VERTS')


@dataclass
class Replacement:
    points: list
    loops: dict
    supports: dict
    check_faces: set
    retained_warp: frozenset = frozenset()

    def absorb_slivers(self, minimum=0.):
        """Remove only generated fragments, before area and width checks."""
        from mathutils import Vector
        from mathutils.geometry import normal
        from .limits import CONTACT, MIN_AREA, PLANAR
        from .panels import join
        for key in list(self.loops):
            if not isinstance(key, tuple) or len(self.loops[key]) != 3:
                continue
            tri = self.loops[key]
            a,b,c = (Vector(self.points[i]) for i in tri)
            cross = (b-a).cross(c-a)
            length = max((b-a).length,(c-a).length,(c-b).length)
            if not cross.length or (cross.length >= 2*MIN_AREA and
                                    cross.length >= (minimum-CONTACT)*length):
                continue
            for other, ring in self.loops.items():
                if key == other:
                    continue
                merged = join(list(ring), list(tri))
                if not merged:
                    continue
                n = normal([Vector(self.points[i]) for i in ring])
                if n.dot(cross.normalized()) < .999999:
                    continue
                if any(abs(n.dot(Vector(self.points[i])-a)) > PLANAR for i in merged):
                    continue
                self.loops[other] = merged
                self.check_faces.add(other)
                self.check_faces.discard(key)
                del self.loops[key]
                break

    def validate_face(self, idx, face):
        face.normal_update()
        expected = self.supports[idx]
        if expected is not None and dot(face.normal, expected.normal) < 0.99999:
            raise ValueError("Reversed face")

    def validate_surface(self, verts, faces, closed):
        edges = {e for v in verts for e in v.link_edges}
        if any(not v.is_manifold for v in verts) or (closed and
                any(not e.is_manifold for e in edges)):
            raise ValueError("Invalid corner fan")
        validate_patch(edges, (faces[k] for k in self.check_faces), {},
                       retained_warp={faces[k] for k in self.retained_warp})

    def build(self, bm, *, closed):
        """Stage a disconnected candidate. A failed check leaves no geometry."""
        verts = []
        try:
            for point in self.points:
                verts.append(bm.verts.new(point))
            new = {}
            for idx, ids in self.loops.items():
                if len(ids) < 3:
                    raise ValueError("Collapsed panel")
                f = bm.faces.new([verts[i] for i in ids])
                self.validate_face(idx, f)
                new[idx] = f
            self.validate_surface(verts, new, closed)
            return verts, new
        except Exception:
            discard(bm, verts)
            raise


def supported_replacement(points, loops, planes, targets, *, reconcile, affected=None):
    """Plane-driven edits constrain every fragment of a changed surface."""
    supports = {}
    for key in loops:
        index = source_index(key)
        supports[key] = targets[index] if index in targets else planes[index]
    if reconcile and (affected is None or affected):
        # Refit only the affected warped patch when its extent is known.
        constraints = [[] for _ in points]
        for key, ids in loops.items():
            for j in ids:
                constraints[j].append(supports[key])
        moving = None if affected is None else {j for k,ids in loops.items()
                                                if source_index(k) in affected for j in ids}
        points = [closest_intersection(p, group) if moving is None or i in moving else p
                  for i,(p,group) in enumerate(zip(points, constraints))]
    return Replacement(points, loops, supports, set(loops))
