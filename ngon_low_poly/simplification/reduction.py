"""Build a large vertex-reduction proposal from independent edge collapses."""
import bmesh
from ..geometry.topology import index_mesh, validate


def independent_edges(mesh, limit, allowed=None):
    # Use a link condition and disjoint incident faces. In particular,
    # never collapse two sides of the same triangle in one pass.
    ranked = []
    protected = set()
    for e in mesh.edges:
        if allowed is not None and any(v not in allowed for v in e.verts):
            continue
        if not e.smooth or e.seam or (e.is_manifold and
                e.link_faces[0].material_index != e.link_faces[1].material_index):
            protected.update(e.verts)
            continue
        if not e.is_manifold:
            continue
        a, b = e.verts
        length = (a.co - b.co).length_squared
        bend = max(0, 1 - e.link_faces[0].normal.dot(e.link_faces[1].normal))
        ranked.append((length * (1 + 10*bend), e.index, e))
    occupied = set()
    result = []
    for _, _, e in sorted(ranked):
        a, b = e.verts
        if a in protected or b in protected or a.is_boundary or b.is_boundary:
            continue
        faces = set(a.link_faces) | set(b.link_faces)
        if not faces.isdisjoint(occupied):
            continue
        adjacent = {ed.other_vert(a) for ed in a.link_edges}
        if sum(ed.other_vert(b) in adjacent for ed in b.link_edges) != 2:
            continue
        midpoint = (a.co + b.co) * .5
        # Reject inversions locally before assembling a large batch.
        for face in faces:
            if face in e.link_faces:
                continue
            loop = next(l for l in face.loops if l.vert == a or l.vert == b)
            left = loop.link_loop_next.vert.co - midpoint
            right = loop.link_loop_prev.vert.co - midpoint
            if left.cross(right).dot(face.normal) <= 1e-9:
                break
        else:
            occupied.update(faces)
            result.append(e)
            if len(result) == limit:
                break
    return result


def strip_edges(mesh, limit):
    """Match opposite edges across quads, including triangulated flat quads."""
    opposite = {}
    visited = set()
    for face in mesh.faces:
        if face in visited:
            continue
        sides = list(face.edges)
        if len(sides) == 3:
            flat = [e for e in sides if e.is_manifold and e.calc_face_angle() < .001]
            if len(flat) != 1:
                continue
            diagonal = flat[0]
            other = next(f for f in diagonal.link_faces if f != face)
            if other in visited or len(other.edges) != 3:
                continue
            visited.add(other)
            sides = [e for e in sides + list(other.edges) if e != diagonal]
        if len(sides) == 4:
            for e in sides:
                match = next((s for s in sides if all(v not in e.verts for v in s.verts)), None)
                if match is not None:
                    opposite.setdefault(e, []).append(match)
        visited.add(face)
    if not opposite:
        return []
    rings = []
    seen = set()
    for seed in opposite:
        if seed in seen:
            continue
        ring, stack = [], [seed]
        while stack:
            edge = stack.pop()
            if edge in seen:
                continue
            ring.append(edge)
            seen.add(edge)
            stack.extend(opposite.get(edge, ()))
        if len(ring) >= 4 and all(len(opposite.get(e, ())) == 2 for e in ring):
            rings.append(ring)
    # Follow one family at a time. In a regular grid consecutive rings
    # share vertices, so choosing every other ring preserves the pattern.
    rings.sort(key=lambda ring: (-len(ring), min(e.index for e in ring)))
    used, result = set(), []
    for ring in rings:
        if len(result)+len(ring) > limit:
            continue
        verts = {v for e in ring for v in e.verts}
        if len(verts) != 2*len(ring) or not used.isdisjoint(verts):
            continue
        if any(e.seam or not e.smooth or not e.is_manifold or
               e.link_faces[0].material_index != e.link_faces[1].material_index
               for v in verts for e in v.link_edges):
            continue
        result.extend(ring)
        used.update(verts)
    return result


def reduce_vertices(mesh, budget, batch_size, strips=False):
    original = len(mesh.verts)
    if strips:
        edges = strip_edges(mesh, budget)
        if not edges:
            return 0
        characteristic = len(mesh.verts) - len(mesh.edges) + len(mesh.faces)
        previous_normals = {f: f.normal.copy() for f in mesh.faces}
        # Bind edges before any index tables change.
        for i in range(0, len(edges), batch_size):
            bmesh.ops.collapse(mesh, edges=edges[i:i+batch_size], uvs=True)
        index_mesh(mesh)
        if (original - len(mesh.verts) != len(edges) or
                len(mesh.verts)-len(mesh.edges)+len(mesh.faces) != characteristic):
            raise ValueError("Invalid strip collapse")
        validate(mesh, previous_normals)
        if len(edges) == budget:
            return budget
    polygons = [f for f in mesh.faces if len(f.verts) > 3]
    if polygons:
        bmesh.ops.triangulate(mesh, faces=polygons)
        index_mesh(mesh)
    characteristic = len(mesh.verts) - len(mesh.edges) + len(mesh.faces)
    while original - len(mesh.verts) < budget:
        remaining = budget - (original - len(mesh.verts))
        edges = independent_edges(mesh, min(batch_size, remaining))
        if not edges:
            break
        previous = len(mesh.verts)
        previous_normals = {f: f.normal.copy() for f in mesh.faces}
        bmesh.ops.collapse(mesh, edges=edges, uvs=True)
        index_mesh(mesh)
        if (previous - len(mesh.verts) != len(edges) or
                len(mesh.verts)-len(mesh.edges)+len(mesh.faces) != characteristic):
            raise ValueError("Unexpected collapse topology")
        validate(mesh, previous_normals)
    return original - len(mesh.verts)
