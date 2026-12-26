"""Object-space plane operations on three-component sequences."""
from math import sqrt, sin, cos
from typing import NamedTuple


def dot(a, b):
    # Keep Python's compensated float sum, without a generator per corner.
    return sum((a[0]*b[0], a[1]*b[1], a[2]*b[2]))


def add(a, b):
    return a[0]+b[0], a[1]+b[1], a[2]+b[2]


def scale(a, s):
    return a[0]*s, a[1]*s, a[2]*s


def cross(a, b):
    x, y, z = a
    u, v, w = b
    return y*w-z*v, z*u-x*w, x*v-y*u


def unit(v):
    length = sqrt(dot(v, v))
    if length < 1e-8:
        raise ValueError("Undefined direction")
    return scale(v, 1/length)


class Plane(NamedTuple):
    normal: tuple
    offset: float

    @classmethod
    def through(cls, normal, point):
        n = unit(normal)
        return cls(n, dot(n, point))

    def translated(self, distance):
        return Plane(self.normal, self.offset + distance)

    def rotated(self, axis, pivot, angle):
        a = unit(axis)
        n = self.normal
        m = add(add(scale(n, cos(angle)), scale(cross(a, n), sin(angle))),
                scale(a, dot(a, n)*(1-cos(angle))))
        return Plane(unit(m), self.offset + dot(m, pivot) - dot(n, pivot))
