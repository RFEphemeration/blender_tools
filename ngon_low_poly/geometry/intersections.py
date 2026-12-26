from .limits import PLANAR
from .planes import add, dot, scale


def closest_intersection(point, planes, tolerance=PLANAR):
    """Project onto successive constraints in the remaining free subspace."""
    basis = []
    result = tuple(point)
    planes = list(planes)
    for normal, offset in planes:
        direction = normal
        for axis in basis:
            direction = add(direction, scale(axis, -dot(direction, axis)))
        length2 = dot(direction, direction)
        if length2 < 1e-12:
            continue
        basis.append(scale(direction, length2**-0.5))
        result = add(result, scale(direction, (offset-dot(normal, result))/length2))
    if any(abs(dot(n, result)-d) > tolerance for n, d in planes):
        raise ValueError("Incompatible planes at a corner")
    return result
