"""Object-space distances. Keep angular and screen tolerances separate."""
CONTACT = 1e-6
PLANAR = 1e-5
MIN_AREA = 1e-10
TRAVEL_MULTIPLIER = 10


class NarrowPanel(ValueError):
    """A valid candidate would create a sliver."""


def panel_width(face):
    """Smallest span perpendicular to a boundary edge, exact for convex panels."""
    points = [v.co for v in face.verts]
    width = float('inf')
    for i, p in enumerate(points):
        axis = face.normal.cross(p - points[i-1]).normalized()
        distances = [axis.dot(q - p) for q in points]
        width = min(width, max(distances) - min(distances))
    return width


def check_width(face, minimum, previous=None):
    if minimum and (width := panel_width(face)) + CONTACT < minimum:
        if previous is None or width + CONTACT < previous:
            raise NarrowPanel(f"Face width {width:.5g} below minimum {minimum:.5g}")


def contact_radius(travel):
    """Account for coordinate precision near the travel cap."""
    return max(4 * CONTACT, travel * 1e-6)


def rotation_limit(face, *neighbors):
    return TRAVEL_MULTIPLIER * max(e.calc_length() for f in (face, *neighbors) for e in f.edges)


def last_valid(requested, accepts, *, start=0.0, steps=24):
    """Bisect a rejected scalar move between its origin and the request."""
    valid, invalid = start, requested
    for _ in range(steps):
        probe = (valid + invalid) * .5
        if accepts(probe):
            valid = probe
        else:
            invalid = probe
    return valid
