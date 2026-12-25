from dataclasses import dataclass
from math import radians


@dataclass(frozen=True)
class Goals:
    vertices: int
    directions: int
    angle: float
    preservation: float
    steps: int
    faces: int = 0
    merge_angle: float = radians(5)
    batch_size: int = 256

    def cost(self, vertices, directions, faces=0):
        return (max(0, vertices-self.vertices)/self.vertices +
                (max(0, faces-self.faces)/self.faces if self.faces else 0) +
                max(0, directions-self.directions)/self.directions)
