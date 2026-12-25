from math import cos, sin, hypot
from functools import lru_cache
from mathutils.kdtree import KDTree
from ..geometry.planes import dot


@lru_cache(maxsize=16384)
def normalized(x, y, z):
    length = hypot(x,y,z)
    if length < 1e-8:
        raise ValueError("Undefined face direction")
    return x/length, y/length, z/length


def direction_count(faces, angle):
    # Most trial edits on rounded meshes have no shared directions.
    # Avoid sorting, area calculations and member lists in that case.
    tree = KDTree(len(faces))
    for i, f in enumerate(faces):
        tree.insert(f.normal, i)
    tree.balance()
    radius = 2 * sin(angle/2) + 1e-6
    for f in faces:
        if len(tree.find_range(f.normal, radius)) > 1:
            return len(clusters(faces, angle))
    return len(faces)


def clusters(faces, angle):
    """Greedy spherical caps with fixed representatives, largest faces first."""
    groups = []
    threshold = cos(angle)
    ordered = sorted(faces, key=lambda f: -f.calc_area())
    normals = [normalized(*f.normal) for f in ordered]
    tree = KDTree(len(ordered))
    for i, n in enumerate(normals):
        tree.insert(n, i)
    tree.balance()
    # Query chord distance on the unit sphere. Verify the angular test
    # in double precision because Blender's spatial index stores floats.
    radius = 2 * sin(angle/2) + 1e-6
    assigned = set()
    for i, axis in enumerate(normals):
        if i in assigned:
            continue
        members = [i]
        for _, j, _ in tree.find_range(axis, radius):
            if j > i and j not in assigned and dot(axis, normals[j]) >= threshold:
                assigned.add(j)
                members.append(j)
        groups.append((axis, [ordered[j] for j in sorted(members)]))
    return groups
