"""Align selected polygons to a common direction without merging them."""
from collections import deque
from math import atan2

import bpy
from mathutils import Quaternion, Vector

from .common import ImmediateEdit
from ..geometry.constraints import plane, warped
from ..geometry.intersections import closest_intersection
from ..geometry.planes import Plane
from ..geometry.topology import commit


def align(mesh, active, indices, normal, lock):
    source = mesh.faces[active] if active is not None else None
    targets = {mesh.faces[i] for i in indices}
    positions = {v: v.co.copy() for v in source.verts} if source else {}
    pending = set(targets)
    queue = deque([source] if source else [])
    seeds = iter(indices)
    while queue or pending:
        # Walk out from the source. Each disconnected group starts at
        # its own center, with no translation onto the source plane.
        if not queue:
            seed = next(mesh.faces[i] for i in seeds if mesh.faces[i] in pending)
            pending.remove(seed)
            queue.append(seed)
        face = queue.popleft()
        for v in face.verts:
            for neighbor in v.link_faces:
                if neighbor in pending:
                    pending.remove(neighbor)
                    queue.append(neighbor)
        if face == source:
            continue
        anchors = [v for v in face.verts if v in positions]
        pivot = anchors[0].co if anchors else face.calc_center_median()
        if not anchors and source is None:
            # Two neighboring faces can rotate symmetrically around their
            # original shared edge. Isolated faces retain their own centers.
            shared = [v.co for v in face.verts
                      if any(f in targets and f != face for f in v.link_faces)]
            if shared:
                pivot = sum(shared, Vector()) / len(shared)
        origin = positions[anchors[0]] if anchors else pivot
        support = Plane.through(normal, origin)
        rotation = face.normal.rotation_difference(normal)
        if len(anchors) >= 2:
            # Match the direction of the shared hinge after its parent moved.
            a = rotation @ (anchors[1].co - pivot)
            b = positions[anchors[1]] - origin
            rotation = Quaternion(normal, atan2(normal.dot(a.cross(b)), a.dot(b))) @ rotation
        for v in face.verts:
            if v in positions:
                if abs(normal.dot(positions[v]-origin)) > 1e-5:
                    raise ValueError("Shared vertices cannot lie on a parallel plane")
                continue
            point = origin + rotation @ (v.co-pivot)
            fixed = [plane(f) for f in v.link_faces if f not in targets and
                     (lock or (len(f.verts) > 3 and not warped(f)))]
            positions[v] = Vector(closest_intersection(point, [support, *fixed]))
    for v, co in positions.items():
        v.co = co
    for face in targets:
        face.normal_update()
        if warped(face) or (face.normal-normal).length > 1e-5:
            raise ValueError("Cannot align these faces without collapsing or reversing a polygon")


class TransferNormal(ImmediateEdit, bpy.types.Operator):
    bl_idname = "mesh.ngon_transfer_normal"
    bl_label = "Transfer Face Normal"
    bl_description = "Rotate selected faces to the active or average normal, keeping separate polygons"

    mode: bpy.props.EnumProperty(name="Normal", items=[
        ('ACTIVE', "Active Face", "Keep the active face fixed and align the others to it"),
        ('AVERAGE', "Average", "Rotate every selected face to the equally weighted mean direction")],
        default='ACTIVE')
    strict: bpy.props.BoolProperty(name="Lock Neighbor Normals", default=False)

    def invoke(self, context, event):
        import bmesh
        active = bmesh.from_edit_mesh(context.edit_object.data).faces.active
        if active is None or not active.select:
            self.mode = 'AVERAGE'
        return ImmediateEdit.invoke(self, context, event)

    def apply_edit(self, bm):
        active = bm.faces.active if self.mode == 'ACTIVE' else None
        if self.mode == 'ACTIVE' and (active is None or not active.select):
            raise ValueError("Select the source face last")
        indices = [f.index for f in bm.faces if f.select and f != active]
        if len(indices) + int(active is not None) < 2:
            raise ValueError("Select at least two faces")
        if active is None:
            normal = sum((bm.faces[i].normal for i in indices), Vector())
            if normal.length < 1e-6 * len(indices):
                raise ValueError("Selected normals cancel out. Choose Active Face")
            normal.normalize()
        else:
            normal = active.normal.copy()
        source = active.index if active is not None else None
        expected = dict.fromkeys(indices, normal)
        def apply(mesh, lock):
            commit(mesh, lambda m: align(m, source, indices, normal, lock),
                   target_normals=expected, allow_existing_warp=not lock)
        try:
            apply(bm, True)
        except ValueError:
            if self.strict:
                raise
            apply(bm, False)
