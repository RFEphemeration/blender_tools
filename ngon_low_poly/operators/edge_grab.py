"""Additional edge grab modes. Each mode starts from the untouched selection."""
import bpy
import bmesh
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from . import gesture
from .common import check_mesh
from ..geometry.grab import commit_grab, rails
from ..geometry.topology import index_mesh


def cursor_offset(context, center, delta, lock=None):
    """Unproject screen pixels at the selection depth in object space."""
    region = next(r for r in context.area.regions if r.type == 'WINDOW')
    view = context.region_data or context.space_data.region_3d
    matrix = view.perspective_matrix @ context.edit_object.matrix_world
    clip = matrix @ center.to_4d()
    if abs(clip.w) < 1e-8:
        return Vector()
    size = Vector((region.width/2, region.height/2))
    if lock:
        axis = Vector(tuple(float(k == lock) for k in 'XYZ'))
        direction = matrix @ Vector((*axis, 0))
        # Derivative of the projected local axis, in pixels per local unit.
        ray = (direction.xy - clip.xy * (direction.w/clip.w)) / clip.w
        ray = Vector((ray.x*size.x, ray.y*size.y))
        if ray.length > 1e-4:
            return axis * (delta.dot(ray)/ray.length_squared)
        scale = max(matrix[0].xyz.length*size.x, matrix[1].xyz.length*size.y, 1e-6)
        return axis * (delta.x * abs(clip.w) / scale)
    clip.x += delta.x * clip.w / size.x
    clip.y += delta.y * clip.w / size.y
    point = matrix.inverted_safe() @ clip
    return point.xyz / point.w - center if abs(point.w) > 1e-8 else Vector()


class EdgeGrab:
    vertex = False
    grab_mode: bpy.props.EnumProperty(name="Grab Mode", options={'SKIP_SAVE'}, items=[
        ('PUSH', "Push/Pull", ""), ('SLIDE', "Slide", ""), ('FREE', "Free", "")])
    offset: bpy.props.FloatVectorProperty(name="Free Offset", subtype='TRANSLATION', options={'SKIP_SAVE'})
    factor: bpy.props.FloatProperty(name="Slide Factor", min=-1, max=1, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.grab_mode = 'PUSH'
        self.patch = False
        if context.area.type != 'VIEW_3D' or (event.ctrl and not self.planar_shortcut):
            return super().invoke(context, event)
        self.mesh = context.edit_object.data
        self.bm = bmesh.from_edit_mesh(self.mesh)
        edges = [e for e in self.bm.edges if e.select]
        self.single_edge = not self.vertex and len(edges) == 1 and edges[0].is_manifold
        if self.vertex:
            selected = [v for v in self.bm.verts if v.select]
            if len(selected) != 1 or not selected[0].link_faces:
                self.report({'WARNING'}, "Select one surface vertex")
                return {'CANCELLED'}
        elif not edges or self.single_edge:
            self.last_mouse = Vector((event.mouse_x, event.mouse_y))
            return super().invoke(context, event)
        try:
            check_mesh(self.mesh, self.bm)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.start_patch(context, event, 'PUSH')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def start_patch(self, context, event, mode):
        index_mesh(self.bm)
        self.patch = True
        self.patch_error = ""
        self.grab_mode = mode
        self.weld = False
        self.edges_selected = {e for e in self.bm.edges if e.select}
        vertices = ([v for v in self.bm.verts if v.select] if self.vertex else
                    {v for e in self.edges_selected for v in e.verts})
        self.coords = {v: v.co.copy() for v in vertices}
        self.directions = {v: v.normal.copy() for v in self.coords}
        scale_edges = vertices[0].link_edges if self.vertex else self.edges_selected
        self.units_per_pixel = sum(e.calc_length() for e in scale_edges)/len(scale_edges)/200
        self.last_mouse = Vector((event.mouse_x, event.mouse_y))
        self.delta = Vector((0, 0))
        self.lock = 'D' if mode == 'PUSH' and not self.adaptive else None
        self.offset = (0, 0, 0)
        self.factor = self.distance = 0
        self.patch_status(context)

    def patch_status(self, context, error=""):
        label = {'PUSH': f"Push/Pull ({self.lock or 'View'})   X/Y/Z: local   D: normal   G: slide", 'SLIDE': "Restricted slide   G: free move",
                 'FREE': f"Free move ({self.lock or 'View'})   X/Y/Z: local   G: push/pull   Confirm to planarize"}[self.grab_mode]
        if self.grab_mode == 'PUSH' and self.vertex and self.adaptive:
            label += "   Weld on confirm" if self.weld else "   Ctrl: weld to neighbor"
        if self.grab_mode == 'SLIDE' and self.adaptive:
            label += "   Snapped: weld on confirm" if abs(self.factor) == 1 else "   Ctrl: snap to endpoint"
        context.area.header_text_set((error or label) + "   " + gesture.HINT)

    def reset_patch(self):
        for v, p in self.coords.items():
            v.co = p
        self.bm.normal_update()

    def patch_preview(self, context, snap=False):
        self.reset_patch()
        self.patch_error = ""
        self.weld = False
        if self.grab_mode == 'FREE' or (self.grab_mode == 'PUSH' and self.lock != 'D'):
            center = sum(self.coords.values(), Vector()) / len(self.coords)
            offset = cursor_offset(context, center, self.delta, self.lock)
            if snap and self.vertex and self.adaptive and self.grab_mode == 'PUSH' and not self.lock:
                v, = self.coords
                region = next(r for r in context.area.regions if r.type == 'WINDOW')
                view = context.region_data or context.space_data.region_3d
                def project(p):
                    return location_3d_to_region_2d(region, view, context.edit_object.matrix_world @ p)
                dest = project(center+offset)
                best = gesture.SNAP_PIXELS
                for edge in v.link_edges:
                    point = edge.other_vert(v).co
                    screen = project(point)
                    if screen is not None and dest is not None and (screen-dest).length < best:
                        best = (screen-dest).length
                        offset = point-center
                        self.weld = True
            self.distance = 0
            self.offset = offset
            for v in self.coords:
                v.co += offset
        elif self.grab_mode == 'SLIDE' and self.vertex:
            v, = self.coords
            region = next(r for r in context.area.regions if r.type == 'WINDOW')
            view = context.region_data or context.space_data.region_3d
            def project(point):
                return location_3d_to_region_2d(region, view, context.edit_object.matrix_world @ point)
            origin = project(v.co)
            candidates = []
            for edge in v.link_edges:
                w = edge.other_vert(v)
                end = project(w.co)
                if origin is not None and end is not None and (end-origin).length > 1e-4:
                    ray = end-origin
                    candidates.append((ray.normalized().dot(self.delta), ray.length, w))
            if candidates:
                along, length, w = max(candidates, key=lambda item: item[0])
                self.factor = min(.9999, max(0, along/length))
                if snap and self.adaptive and along >= max(.5*length, length-gesture.SNAP_PIXELS):
                    self.factor = 1
                self.offset = w.co-v.co
                v.co = v.co.lerp(w.co, self.factor)
            else:
                self.patch_error = "No visible slide direction"
        elif self.grab_mode == 'SLIDE':
            self.factor = max(-.9999, min(.9999, self.delta.x/gesture.SLIDE_PIXELS))
            if snap and self.adaptive and abs(self.delta.x) >= gesture.SLIDE_PIXELS - gesture.SNAP_PIXELS:
                self.factor = 1 if self.delta.x > 0 else -1
            if self.factor:
                try:
                    for v, w in rails(self.edges_selected, self.factor > 0).items():
                        v.co = v.co.lerp(w.co, abs(self.factor))
                except ValueError as exc:
                    self.patch_error = str(exc) + "   G: free move"
        else:
            self.offset = (0, 0, 0)
            self.distance = self.delta.x * self.units_per_pixel
            for v in self.coords:
                v.co += self.directions[v] * self.distance
        self.refresh(context)
        self.patch_status(context, self.patch_error)

    def apply_edit(self, bm):
        mode = getattr(self, 'grab_mode', 'PUSH')
        if mode == 'PUSH' and not self.vertex:
            edges = [e for e in bm.edges if e.select]
            if len(edges) == 1 and edges[0].is_manifold:
                return super().apply_edit(bm)
        amount = self.factor if mode == 'SLIDE' else self.distance
        if not commit_grab(bm, mode, self.offset, amount, self.adaptive,
                           vertex=self.vertex, weld=getattr(self, 'weld', False)):
            label = "Slide" if mode == 'SLIDE' else "Free move"
            self.report({'WARNING'}, label + " kept. Some connected faces could not be flattened")

    def cancel(self, context):
        if not getattr(self, 'patch', False):
            return super().cancel(context)
        self.reset_patch()
        self.refresh(context)
        context.area.header_text_set(None)

    def modal(self, context, event):
        if event.type == 'G' and gesture.pressed(event):
            mode = {'PUSH': 'SLIDE', 'SLIDE': 'FREE', 'FREE': 'PUSH'}[self.grab_mode]
            self.cancel(context)
            if mode == 'PUSH' and self.single_edge:
                self.patch = False
                self.grab_mode = mode
                self.last_mouse = Vector((event.mouse_x, event.mouse_y))
                return self.start_plane_drag(context, event)
            self.start_patch(context, event, mode)
            return {'RUNNING_MODAL'}
        if not self.patch:
            return super().modal(context, event)
        if event.type in gesture.CANCEL:
            self.cancel(context)
            return {'CANCELLED'}
        if event.type == 'MOUSEMOVE':
            gesture.track_mouse(self, event)
            self.patch_preview(context, gesture.snap_held(event))
        elif (self.adaptive and (self.grab_mode == 'SLIDE' or self.vertex and self.grab_mode == 'PUSH')
              and event.type in gesture.CONTROLS):
            self.patch_preview(context, gesture.snap_held(event))
        elif gesture.pressed(event):
            if (self.grab_mode in {'FREE','PUSH'} and event.type in {'X','Y','Z'}
                    or self.grab_mode == 'PUSH' and event.type == 'D'):
                self.lock = None if self.lock == event.type else event.type
                self.patch_preview(context, event.ctrl)
            elif event.type in gesture.CONFIRM:
                if getattr(self, 'patch_error', ''):
                    self.report({'WARNING'}, self.patch_error)
                    return {'RUNNING_MODAL'}
                if all(v.co == p for v, p in self.coords.items()):
                    self.cancel(context)
                    return {'CANCELLED'}
                snapped = self.weld or abs(self.factor) == 1
                self.reset_patch()
                try:
                    self.apply_edit(self.bm)
                except (ValueError, RuntimeError) as exc:
                    self.patch_preview(context, snapped)
                    self.patch_status(context, str(exc) + "   Adjust or Esc")
                    self.report({'WARNING'}, str(exc))
                    return {'RUNNING_MODAL'}
                self.refresh(context)
                context.area.header_text_set(None)
                return {'FINISHED'}
        return {'RUNNING_MODAL'}
