"""Object-local point and drag projection for the active viewport."""
from mathutils import Vector
from .gesture import SNAP_PIXELS


class DragView:
    def __init__(self, context):
        region = context.region if getattr(context, 'region', None) else None
        if not region or region.type != 'WINDOW':
            region = next(r for r in context.area.regions if r.type == 'WINDOW')
        view = context.region_data or context.space_data.region_3d
        self.world = context.edit_object.matrix_world
        self.projection = view.perspective_matrix
        self.matrix = self.projection @ self.world
        self.size = Vector((region.width/2, region.height/2))

    def project(self, point):
        """Return screen position relative to viewport center and clip weight."""
        clip = self.matrix @ point.to_4d()
        if clip.w <= 1e-8:
            return None
        return Vector((clip.x*self.size.x, clip.y*self.size.y)) / clip.w, clip.w

    def rails(self, vertex):
        start = self.project(vertex.co)
        if start is None:
            return
        for edge in vertex.link_edges:
            other = edge.other_vert(vertex)
            end = self.project(other.co)
            if end is None:
                continue
            ray = end[0] - start[0]
            if ray.length > 1e-4:
                yield other, ray, start[1], end[1]

    def slide(self, vertex, delta, snap):
        """Choose by screen direction, then undo perspective foreshortening."""
        best = None
        for other, ray, start, end in self.rails(vertex):
            along = ray.normalized().dot(delta)
            rank = (along, -abs(along-ray.length), -other.index)
            if best is None or rank > best[0]:
                best = rank, other, ray.length, start, end
        if best is None:
            raise ValueError("No visible slide direction")
        (along, _, _), other, length, start, end = best
        if snap and along >= max(.5*length, length-SNAP_PIXELS):
            return other, 1.0
        u = min(1.0, max(0.0, along/length))
        t = u*start / ((1-u)*end + u*start)
        return other, min(.9999, t)

    def snap_neighbor(self, vertex, delta):
        # Avoid welding to an edge that projects onto the starting point.
        candidates = [((ray-delta).length, other.index, other)
                      for other, ray, _, _ in self.rails(vertex)
                      if (ray-delta).length <= min(SNAP_PIXELS, .5*ray.length)]
        return min(candidates)[2] if candidates else None


def cursor_offset(context, center, delta, lock=None):
    """Unproject screen pixels at the selection depth in object space."""
    projection = DragView(context)
    matrix, size = projection.matrix, projection.size
    clip = matrix @ center.to_4d()
    if abs(clip.w) < 1e-8:
        return Vector()
    if lock:
        axis = Vector(tuple(float(k == lock) for k in 'XYZ'))
        direction = matrix @ Vector((*axis, 0))
        # Derivative of the projected local axis, in pixels per local unit.
        ray = (direction.xy - clip.xy * (direction.w/clip.w)) / clip.w
        ray = Vector((ray.x*size.x, ray.y*size.y))
        world_scale = (projection.world.to_3x3() @ axis).length
        pixel_scale = max(projection.projection[i].xyz.length * size[i] for i in (0, 1))
        reference = max(world_scale * pixel_scale / abs(clip.w), 1e-6)
        if ray.length < .02 * reference:
            # An almost end-on axis amplifies noise. Fall back to the
            # horizontal drag convention at the current viewing depth.
            return axis * (delta.x / reference)
        linear = delta.dot(ray) / ray.length_squared
        # Projecting a displacement t divides by w + t*dw. Invert that
        # relation, bounding magnification near the vanishing point so
        # crossing it cannot reverse the direction of the gesture.
        return axis * (linear / max(.25, 1 - linear * direction.w / clip.w))
    clip.x += delta.x * clip.w / size.x
    clip.y += delta.y * clip.w / size.y
    point = matrix.inverted_safe() @ clip
    return point.xyz / point.w - center if abs(point.w) > 1e-8 else Vector()
