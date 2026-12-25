from dataclasses import dataclass


@dataclass(frozen=True)
class Goals:
    vertices: int
    directions: int
    angle: float
    preservation: float
    steps: int

    def cost(self, vertices, directions):
        return (max(0, vertices-self.vertices)/self.vertices +
                max(0, directions-self.directions)/self.directions)
