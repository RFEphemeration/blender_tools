"""Additional edge grab modes. Each mode starts from the untouched selection."""
import bpy
import bmesh
from .projection import DragView, cursor_offset
from mathutils import Vector
from . import gesture
from .common import check_mesh
from ..geometry.constraints import warped
from ..geometry.grab import bounded_free_offset, commit_grab, grab_selection, rails
from ..geometry.topology import index_mesh
from ..geometry.transfer import replace_mesh


class EdgeGrab:
    vertex = False
    grab_mode: bpy.props.EnumProperty(name="Grab Mode", options={'SKIP_SAVE'}, items=[
        ('PUSH', "Push/Pull", ""), ('SLIDE', "Slide", ""), ('FREE', "Free", "")])
    offset: bpy.props.FloatVectorProperty(name="Free Offset", subtype='TRANSLATION', options={'SKIP_SAVE'})
    factor: bpy.props.FloatProperty(name="Slide Factor", min=-1, max=1, options={'SKIP_SAVE'})

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "grab_mode")
        if self.grab_mode == 'FREE':
            layout.prop(self, "offset")
            return
        if self.grab_mode == 'SLIDE':
            layout.prop(self, "factor")
            if self.vertex:
                layout.prop(self, "offset", text="Slide Toward")
            return
        if not self.vertex:
            single = getattr(self, 'single_edge', None)
            if single is None:
                bm = bmesh.from_edit_mesh(context.edit_object.data)
                selected = [e for e in bm.edges if e.select]
                single = len(selected) == 1 and selected[0].is_manifold
            if single:
                layout.prop(self, "direction")
                if self.direction == 'VIEW':
                    layout.prop(self, "offset", text="Direction Vector")
                layout.prop(self, "distance")
                layout.prop(self, "parallel")
                return
        layout.prop(self, "offset", text="Local Offset")
        if not any(self.offset):
            layout.prop(self, "distance", text="Normal Distance")
        elif self.vertex and self.adaptive:
            layout.prop(self, "weld")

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
        self.number_text = ""
        self.free_origin = Vector()
        self.patch = True
        self.patch_error = ""
        self.grab_mode = mode
        self.weld = False
        self.limit_snapshot = None
        self.capture_patch()
        self.last_mouse = Vector((event.mouse_x, event.mouse_y))
        self.delta = Vector((0, 0))
        self.lock = 'D' if mode == 'PUSH' and not self.adaptive else None
        self.offset = (0, 0, 0)
        self.factor = self.distance = 0
        self.patch_status(context)

    def capture_patch(self):
        self.edges_selected = {e for e in self.bm.edges if e.select}
        vertices = ([v for v in self.bm.verts if v.select] if self.vertex else
                    {v for e in self.edges_selected for v in e.verts})
        self.coords = {v: v.co.copy() for v in vertices}
        self.directions = {v: v.normal.copy() for v in self.coords}
        self.patch_faces = {f for v in self.coords for f in v.link_faces}
        self.patch_vertices = {v for f in self.patch_faces for v in f.verts}
        scale_edges = vertices[0].link_edges if self.vertex else self.edges_selected
        self.units_per_pixel = sum(e.calc_length() for e in scale_edges)/len(scale_edges)/200

    def patch_readout(self):
        if self.grab_mode == 'SLIDE':
            label = f"Slide {self.factor:+.1%}"
            if self.adaptive:
                label += "   Weld on confirm" if abs(self.factor) == 1 else "   Ctrl: snap"
            return label + "   G: free move"
        if self.lock == 'D':
            value = f"Normal {self.distance:+.5g}"
        elif self.lock:
            value = f"Local {self.lock} {self.offset['XYZ'.index(self.lock)]:+.5g}"
        else:
            value = f"View {Vector(self.offset).length:.5g}"
        if self.grab_mode == 'FREE':
            return f"Free move   {value}   X/Y/Z: local   G: push/pull"
        label = f"Push/pull   {value}"
        if self.vertex and self.adaptive and not self.lock:
            label += "   Weld on confirm" if self.weld else "   Ctrl: weld"
        return label + "   X/Y/Z: local   D: normal   G: slide"

    def patch_status(self, context):
        label = self.patch_readout()
        if self.limit_snapshot is not None:
            label = "Planar limit   " + label
        if self.number_text:
            label = gesture.number_header(self.number_text, label, self.patch_error)
        else:
            label = gesture.drag_header(label, error=self.patch_error)
        context.area.header_text_set(label)

    def reset_patch(self):
        if self.limit_snapshot is not None:
            try:
                replace_mesh(self.bm, self.limit_snapshot)
            finally:
                self.limit_snapshot.free()
                self.limit_snapshot = None
            self.capture_patch()
            return True
        for v, p in self.coords.items():
            v.co = p
        return False

    def refresh_patch(self, context, replaced):
        # Only coordinates change while dragging. Each incident face affects
        # the normals of all its vertices, including stationary neighbors.
        if len(self.patch_vertices) * 8 > len(self.bm.verts):
            self.bm.normal_update()
        else:
            for face in self.patch_faces:
                face.normal_update()
            for vertex in self.patch_vertices:
                vertex.normal_update()
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=replaced)
        context.area.tag_redraw()

    def patch_preview(self, context, snap=False):
        replaced = self.reset_patch()
        self.patch_error = ""
        self.weld = False
        try:
            if gesture.incomplete(self.number_text):
                raise ValueError("Enter a value")
            value = float(self.number_text) if self.number_text else None
            self.place_patch(context, snap and value is None, value)
        except ValueError as exc:
            self.patch_error = str(exc)
        self.refresh_patch(context, replaced)
        self.patch_status(context)

    def place_patch(self, context, snap, value):
        if self.grab_mode == 'SLIDE' and value is not None:
            if abs(value) > 1 or (self.vertex and value < 0):
                raise ValueError("Use 0 to 1" if self.vertex else "Use -1 to 1")
            if abs(value) == 1 and not self.adaptive:
                raise ValueError("Enable topology changes to weld at 1")
        if self.grab_mode == 'FREE' or (self.grab_mode == 'PUSH' and self.lock != 'D'):
            center = sum(self.coords.values(), Vector()) / len(self.coords)
            base = self.free_origin.copy()
            if self.lock:
                for i, axis in enumerate('XYZ'):
                    if axis != self.lock:
                        base[i] = 0
            offset = base + cursor_offset(context, center + base, self.delta, self.lock)
            if value is not None:
                if self.lock:
                    offset = Vector(tuple(value if k == self.lock else 0 for k in 'XYZ'))
                elif value and not (self.delta.length_squared or base.length_squared):
                    raise ValueError("Choose an axis or drag to set the direction")
                else:
                    offset = offset.normalized() * value
            if snap and self.vertex and self.adaptive and self.grab_mode == 'PUSH' and not self.lock:
                v, = self.coords
                other = DragView(context).snap_neighbor(v, self.delta)
                if other is not None:
                    offset = other.co - center
                    self.weld = True
            self.distance = 0
            self.offset = offset
            for v in self.coords:
                v.co += offset
        elif self.grab_mode == 'SLIDE' and self.vertex:
            v, = self.coords
            if value is not None and not self.delta.length_squared:
                raise ValueError("Point toward a slide edge")
            other, factor = DragView(context).slide(v, self.delta, snap and self.adaptive)
            self.factor = factor if value is None else value
            self.offset = other.co - v.co
            v.co = v.co.lerp(other.co, self.factor)
        elif self.grab_mode == 'SLIDE':
            self.factor = max(-.9999, min(.9999, self.delta.x/gesture.SLIDE_PIXELS))
            if value is not None:
                self.factor = value
            elif snap and self.adaptive and abs(self.delta.x) >= gesture.SLIDE_PIXELS - gesture.SNAP_PIXELS:
                self.factor = 1 if self.delta.x > 0 else -1
            if self.factor:
                try:
                    for v, w in rails(self.edges_selected, self.factor > 0).items():
                        v.co = v.co.lerp(w.co, abs(self.factor))
                except ValueError as exc:
                    self.patch_error = str(exc) + "   G: free move"
        else:
            self.offset = (0, 0, 0)
            self.distance = self.delta.x * self.units_per_pixel if value is None else value
            for v in self.coords:
                v.co += self.directions[v] * self.distance

    def offer_free_limit(self, context):
        # A rejected endpoint must not silently commit a different move.
        offset = bounded_free_offset(self.bm, self.offset, vertex=self.vertex)
        if not offset.length_squared:
            return False
        # Preview the same intact fit or local partition used on redo.
        # Keep the source only until confirmation or the next adjustment.
        self.limit_snapshot = self.bm.copy()
        try:
            planar = commit_grab(self.bm, 'FREE', offset, 0, True,
                                 vertex=self.vertex, weld=False)
        except (ValueError, RuntimeError):
            self.reset_patch()
            return False
        if not planar:
            self.reset_patch()
            return False
        self.free_origin = offset.copy()
        self.delta.zero()
        self.offset = offset
        self.refresh(context)
        self.patch_status(context)
        return True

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
            _, _, faces = grab_selection(bm, self.vertex)
            count = sum(warped(f) for f in faces)
            if count:
                detail = "1 connected face is" if count == 1 else f"{count} connected faces are"
                self.report({'WARNING'}, f"{label} kept. {detail} non-planar")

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
        text = gesture.edit_number(self.number_text, event)
        if text is not None:
            self.number_text = text
            self.patch_preview(context, gesture.snap_held(event))
        elif self.number_text and event.type in gesture.CONTROLS:
            return {'RUNNING_MODAL'}
        elif event.type == 'MOUSEMOVE':
            if (self.limit_snapshot is not None
                    and self.last_mouse == Vector((event.mouse_x, event.mouse_y))):
                return {'RUNNING_MODAL'}
            gesture.track_mouse(self, event)
            if self.number_text and (self.lock or self.grab_mode == 'SLIDE' and not self.vertex):
                return {'RUNNING_MODAL'}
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
                    return {'RUNNING_MODAL'}
                if self.limit_snapshot is not None:
                    self.limit_snapshot.free()
                    self.limit_snapshot = None
                    context.area.header_text_set(None)
                    return {'FINISHED'}
                if all(v.co == p for v, p in self.coords.items()):
                    self.cancel(context)
                    return {'CANCELLED'}
                snapped = self.weld or abs(self.factor) == 1
                self.reset_patch()
                try:
                    self.apply_edit(self.bm)
                except (ValueError, RuntimeError) as exc:
                    if (isinstance(exc, ValueError) and self.adaptive
                            and self.grab_mode == 'FREE' and not self.number_text
                            and self.offer_free_limit(context)):
                        return {'RUNNING_MODAL'}
                    self.patch_preview(context, snapped)
                    self.patch_error = str(exc)
                    self.patch_status(context)
                    return {'RUNNING_MODAL'}
                self.refresh(context)
                context.area.header_text_set(None)
                return {'FINISHED'}
        return {'RUNNING_MODAL'}
