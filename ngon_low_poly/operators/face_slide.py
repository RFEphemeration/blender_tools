"""Rigid face-region grabs alongside the ordinary single-plane slide."""
import bmesh
import bpy
from mathutils import Vector
from . import gesture
from .common import check_mesh
from .fixed_region import FixedRegion
from .edge_grab import PlanePicker, plane_axes
from .projection import DragView, cursor_offset
from ..geometry.constraints import plane
from ..geometry.grab import commit_grab
from ..geometry.topology import index_mesh


def adjacent_edge(view, edges, mouse):
    """Pick a projected segment, ignoring end-on edges and distant lines."""
    xy = mouse - Vector((view.region.x, view.region.y)) - view.size
    hits = []
    for edge in edges:
        a, b = (view.project(v.co) for v in edge.verts)
        if not a or not b:
            continue
        ray = b[0] - a[0]
        if ray.length < 2:
            continue
        t = max(0., min(1., (xy-a[0]).dot(ray) / ray.length_squared))
        gap = (xy-a[0]-ray*t).length
        if gap <= 8:
            depth = 1 / ((1-t)/a[1] + t/b[1])
            hits.append((gap, depth, edge.index, edge))
    return min(hits)[-1] if hits else None


def rail_axis(edge):
    a, b = sorted(edge.verts, key=lambda v: v.index)
    return (b.co - a.co).normalized()


class FaceSlide(PlanePicker):
    adaptive = False
    group = alt = False
    rail_index: bpy.props.IntProperty(default=-1, options={'HIDDEN', 'SKIP_SAVE'})

    def track_normal(self, context, center, axis):
        # Keep projection fixed at the original selection, even as its rim changes.
        self.drag_axis = axis.copy()
        self.drag_center = center.copy()
        self.drag_context = context if getattr(context, "region_data", None) else None
        if self.drag_context:
            view = DragView(context)
            start = view.project(center)
            end = view.project(center + axis*self.units_per_pixel)
            if start and end:
                pixels = (end[0]-start[0]).length
                if pixels > .02:
                    self.units_per_pixel /= pixels

    def normal_pixels(self):
        if not self.drag_context:
            return self.delta.x
        movement = cursor_offset(self.drag_context, self.drag_center, self.delta, axis=self.drag_axis)
        return movement.dot(self.drag_axis)/self.units_per_pixel

    def handle_motion(self, event):
        if event.type != 'MOUSEMOVE' or not getattr(self, 'drag_context', None):
            return super().handle_motion(event)
        pixels = self.normal_pixels()
        if pixels == self.pixels:
            return False
        self.pixels = pixels
        self.set_amount(pixels)
        self.snap_requested = gesture.snap_held(event)
        return True

    def draw(self, context):
        if self.rail_index >= 0:
            self.layout.label(text=f"Along edge {self.rail_index}")
        elif self.plane_ids:
            self.layout.prop(self, "plane_face")
            if self.plane_face != 'NONE':
                self.layout.prop(self, "plane_u")
                self.layout.prop(self, "plane_v")
                return
        self.layout.prop(self, "distance")

    def invoke(self, context, event):
        self.mesh = context.edit_object.data
        self.bm = bmesh.from_edit_mesh(self.mesh)
        self.group = sum(f.select for f in self.bm.faces) > 1
        self.alt = False
        self.plane_face, self.plane_ids, self.rail_index = 'NONE', '', -1
        self.last_mouse = Vector((event.mouse_x, getattr(event, "mouse_y", 0)))
        self.delta = Vector((0, 0))
        if not self.group or context.area.type != 'VIEW_3D' or (event.ctrl and not self.planar_shortcut):
            return super().invoke(context, event)
        try:
            check_mesh(self.mesh, self.bm)
            self.prepare_region(context)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.number_text = ""
        self.preview_group(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def prepare_region(self, context):
        index_mesh(self.bm)
        faces = [f for f in self.bm.faces if f.select]
        active = self.bm.faces.active
        self.face = active if active in faces else faces[0]
        self.group_normal = Vector(plane(self.face).normal)
        self.region = FixedRegion(self.bm, faces, self.adaptive) if self.group else None
        self.coords = {v: v.co.copy() for f in faces for v in f.verts}
        self.center = sum(self.coords.values(), Vector()) / len(self.coords)
        self.rails = {e for v in self.coords for e in v.link_edges
                      if sum(f.select for f in e.link_faces) < 2}
        adjacent = {f for v in self.coords for f in v.link_faces if not f.select}
        self.capture_planes(context, adjacent or faces, self.center)
        if self.group:
            self.units_per_pixel = sum(e.calc_length() for e in self.face.edges) / (200*len(self.face.edges))
            self.track_normal(context, self.center, self.group_normal)

    def restore_region(self):
        if self.region:
            self.region.restore()
            return
        for v, co in self.coords.items():
            v.co = co
        self.bm.normal_update()

    def apply_edit(self, bm):
        faces = [f for f in bm.faces if f.select]
        if not faces:
            raise ValueError("Select at least one face")
        if getattr(self, 'rail_index', -1) >= 0:
            offset = rail_axis(bm.edges[self.rail_index]) * self.distance
        elif getattr(self, 'plane_face', 'NONE') != 'NONE':
            face = bm.faces[int(self.plane_face[1:])]
            u, v = plane_axes(face.normal)
            offset = u*self.plane_u + v*self.plane_v
        elif len(faces) > 1:
            active = bm.faces.active
            offset = Vector(plane(active if active in faces else faces[0]).normal) * self.distance
        else:
            return self.apply_normal(bm)
        if offset.length_squared and len(faces) > 1:
            region = FixedRegion(bm, faces, self.adaptive)
            return region.apply({v: co+offset for v,co in region.original.items()})
        if offset.length_squared:
            minimum = bpy.context.window_manager.ngon_min_width if self.adaptive else 0.
            commit_grab(bm, 'PUSH', offset, 0., self.adaptive, vertex=False,
                        weld=False, minimum=minimum, group=True)

    def preview_group(self, context):
        self.restore_region()
        self.error = ""
        try:
            if gesture.incomplete(self.number_text):
                raise ValueError("Enter a value")
            value = float(self.number_text) if self.number_text else None
            if self.plane_face != 'NONE':
                normal = self.planes[self.plane_index][1]
                offset = DragView(context).plane_offset(self.center, self.delta, normal)
                if value and not offset.length_squared:
                    raise ValueError("Drag to set the direction")
                offset = self.store_plane_offset(offset if value is None else offset.normalized()*value)
                label = f"{self.plane_label()}   U {self.plane_u:+.5g}   V {self.plane_v:+.5g}"
            else:
                if self.rail_index >= 0:
                    axis = rail_axis(self.bm.edges[self.rail_index])
                    amount = cursor_offset(context, self.center, self.delta, axis=axis).dot(axis)
                    label = f"Edge {self.rail_index}"
                else:
                    axis = self.group_normal
                    amount = self.normal_pixels() * self.units_per_pixel
                    label = "Group along active normal"
                self.distance = amount if value is None else value
                offset = axis*self.distance
                label += f"   {self.distance:+.5g}"
            if self.region:
                self.region.apply({v: co+offset for v,co in self.coords.items()}, preview=True)
            else:
                for v, co in self.coords.items():
                    v.co = co + offset
        except ValueError as exc:
            self.error = str(exc)
            label = ""
        self.bm.normal_update()
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=self.group and self.adaptive)
        context.area.header_text_set(gesture.drag_header(label, error=self.error,
                                     controls="Alt: adjacent edge or face   "))

    def cancel(self, context):
        self.clear_highlight()
        if self.group or self.alt:
            self.restore_region()
            bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=self.group and self.adaptive)
            context.area.header_text_set(None)
        else:
            super().cancel(context)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            if hasattr(self, 'last_mouse'):
                mouse = Vector((event.mouse_x, getattr(event, "mouse_y", 0)))
                self.delta += (mouse - self.last_mouse) * gesture.gain(event)
                self.last_mouse = mouse
        if event.type in {'LEFT_ALT', 'RIGHT_ALT'} and gesture.pressed(event) and not self.alt:
            if not self.group:
                self.restore()
                self.refresh(context)
                self.showing_limit = None
                self.prepare_region(context)
            self.restore_region()
            mouse = Vector((event.mouse_x, getattr(event, "mouse_y", 0)))
            view = DragView(context)
            edge = adjacent_edge(view, self.rails, mouse)
            if edge:
                self.alt = True
                self.rail_index = edge.index
                self.highlight_ring(view, [v.co for v in edge.verts])
            else:
                self.pick_plane(context, event)
            self.preview_group(context)
            return {'RUNNING_MODAL'}
        if self.alt and event.type in {'LEFT_ALT', 'RIGHT_ALT'} and event.value == 'RELEASE':
            self.restore_region()
            self.clear_highlight()
            self.alt, self.rail_index, self.plane_face = False, -1, 'NONE'
            if self.group:
                self.preview_group(context)
            else:
                self.pixels, self.last_x = self.normal_pixels(), event.mouse_x
                self.set_amount(self.pixels)
                self.mouse_amount = self.distance
                if self.number_text:
                    self.preview_number(context)
                else:
                    self.preview(context)
            return {'RUNNING_MODAL'}
        if not (self.alt or self.group):
            return super().modal(context, event)
        if event.type in gesture.CANCEL:
            self.cancel(context)
            return {'CANCELLED'}
        text = gesture.edit_number(self.number_text, event)
        if text is not None or event.type == 'MOUSEMOVE':
            if text is not None:
                self.number_text = text
            self.preview_group(context)
        elif event.type in gesture.CONFIRM and gesture.pressed(event) and not self.error:
            if all(v.co == p for v, p in self.coords.items()):
                self.cancel(context)
                return {'CANCELLED'}
            self.restore_region()
            try:
                self.apply_edit(self.bm)
            except (ValueError, RuntimeError) as exc:
                self.preview_group(context)
                self.error = str(exc)
                context.area.header_text_set(gesture.drag_header("", error=self.error))
                return {'RUNNING_MODAL'}
            self.clear_highlight()
            bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=self.adaptive)
            context.area.header_text_set(None)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}
