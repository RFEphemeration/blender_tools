from functools import partial
from math import cos
import bmesh
from ..geometry.constraints import fit
from ..geometry.planes import Plane, dot
from ..geometry.topology import merge


def collapse(mesh, index):
    bmesh.ops.collapse(mesh, edges=[mesh.edges[index]], uvs=True)


def align(mesh, indices, axis):
    faces = [mesh.faces[i] for i in indices]
    fit({face: Plane.through(axis, face.calc_center_median()) for face in faces})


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
                yield partial(merge, first=a.index, second=b.index, average=True)
        if reduce_vertices and all(not v.is_boundary or edge.is_boundary for v in edge.verts):
            yield partial(collapse, index=edge.index)
    if reduce_normals:
        for axis, faces in groups:
            others = [n for n, _ in groups if n != axis]
            if others:
                nearest = max(others, key=lambda n: dot(axis, n))
                if dot(axis, nearest) > 0:
                    # Moving one of several parallel faces would leave its
                    # original direction in the global set.
                    yield partial(align, indices=tuple(f.index for f in faces), axis=nearest)
