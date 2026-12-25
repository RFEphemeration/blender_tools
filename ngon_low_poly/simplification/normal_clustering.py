from math import cos
from ..geometry.planes import dot, unit


def clusters(faces, angle):
    """Greedy spherical caps with fixed representatives, largest faces first."""
    groups = []
    threshold = cos(angle)
    for face in sorted(faces, key=lambda f: -f.calc_area()):
        n = unit(face.normal)
        for axis, members in groups:
            if dot(n, axis) >= threshold:
                members.append(face)
                break
        else:
            groups.append((n, [face]))
    return groups
