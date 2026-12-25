"""Object-space plane operations on ordinary sequences."""
from math import sqrt, sin, cos
from typing import NamedTuple


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def add(a, b):
    return tuple(x+y for x, y in zip(a, b))


def scale(a, s):
    return tuple(x*s for x in a)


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
