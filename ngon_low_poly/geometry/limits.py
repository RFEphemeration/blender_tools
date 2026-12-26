"""Object-space distances. Keep angular and screen tolerances separate."""
CONTACT = 1e-6
PLANAR = 1e-5
MIN_AREA = 1e-10
SHORT_EDGE = 10 * CONTACT
TRAVEL_MULTIPLIER = 10


def contact_radius(travel):
    """Account for coordinate precision near the travel cap."""
    return max(4 * CONTACT, travel * 1e-6)


def rotation_limit(face, *neighbors):
    return TRAVEL_MULTIPLIER * max(e.calc_length() for f in (face, *neighbors) for e in f.edges)
