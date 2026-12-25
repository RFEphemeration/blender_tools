from dataclasses import dataclass
from math import cos
import bmesh
from mathutils.kdtree import KDTree
from ..geometry.constraints import fit
from ..geometry.planes import Plane, dot
from ..geometry.topology import merge_faces


@dataclass(frozen=True)
class Candidate:
    kind: str
    indices: tuple
    priority: float
    axis: tuple = ()

    def footprint(self, bm):
        if self.kind == 'collapse':
            verts = bm.edges[self.indices[0]].verts
        else:
            verts = {v for i in self.indices for v in bm.faces[i].verts}
        return {f.index for v in verts for f in v.link_faces}


def apply_batch(mesh, batch):
    # Resolve every reference before mutating BMesh lookup tables.
    kind = batch[0].kind
    if kind == 'collapse':
        edges = [mesh.edges[item.indices[0]] for item in batch]
        bmesh.ops.collapse(mesh, edges=edges, uvs=True)
    elif kind == 'merge':
        pairs = [(mesh.faces[a], mesh.faces[b]) for a,b in (item.indices for item in batch)]
        for a,b in pairs:
            merge_faces(mesh, a, b, average=True)
    else:
        targets = {}
        for item in batch:
            for i in item.indices:
                face = mesh.faces[i]
                targets[face] = Plane.through(item.axis, face.calc_center_median())
        fit(targets)


def shortlist(bm, pool, limits):
    """Prefer short edges and small changes of normal, one batch per kind."""
    for kind, limit in limits.items():
        if limit <= 0:
            continue
        batch, used = [], set()
        for item in sorted((c for c in pool if c.kind == kind), key=lambda c: c.priority):
            footprint = item.footprint(bm)
            if used.isdisjoint(footprint):
                batch.append(item)
                used.update(footprint)
                if len(batch) == limit:
                    break
        if batch:
            yield batch


def candidates(bm, groups, reduce_vertices, reduce_normals, reduce_faces, merge_angle):
    """Yield a replayable edit."""
    threshold = cos(merge_angle)
    for edge in bm.edges:
        if edge.seam or not edge.smooth:
            continue
        if edge.is_manifold:
            a, b = edge.link_faces
            if a.material_index != b.material_index:
                continue
            similarity = a.normal.dot(b.normal)
            if ((reduce_faces and similarity >= threshold - 1e-7)
                    or (reduce_normals and similarity < 0.9999999)):
                yield Candidate('merge', (a.index, b.index), 1 - similarity)
        if reduce_vertices and all(not v.is_boundary or edge.is_boundary for v in edge.verts):
            yield Candidate('collapse', (edge.index,), edge.calc_length())
    if reduce_normals and len(groups) > 1:
        tree = KDTree(len(groups))
        for i, (axis, _) in enumerate(groups):
            tree.insert(axis, i)
        tree.balance()
        for i, (axis, faces) in enumerate(groups):
            radius = tree.find_n(axis, 2)[-1][2] + 1e-6
            nearby = (j for _, j, _ in tree.find_range(axis, radius) if j != i)
            j = max(nearby, key=lambda j: (dot(axis, groups[j][0]), -j))
            nearest = groups[j][0]
            if dot(axis, nearest) > 0:
                yield Candidate('align', tuple(f.index for f in faces), 1-dot(axis, nearest), nearest)
