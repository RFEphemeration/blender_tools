"""Additional edge grab modes. Each mode starts from the untouched selection."""
import bpy
import bmesh
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from .common import check_mesh
from .planarize import relax_planes
from ..geometry.constraints import warped
from ..geometry.panels import partition, split_panel, tessellate
from ..geometry.topology import commit, index_mesh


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


def rails(edges, positive):
    # Orient each chain so the same side of consecutive edges is used.
    result = {}
    pending = set(edges)
    while pending:
        seed = min(pending, key=lambda e: e.index)
        stack = [(seed, *seed.verts)]
        while stack:
            edge, a, b = stack.pop()
            if edge not in pending:
                continue
            pending.remove(edge)
            for v, other in ((a, b), (b, a)):
                adjacent = [e for e in v.link_edges if e in edges and e != edge]
                if len(adjacent) > 1:
                    raise ValueError("Slide needs a non-branching edge chain")
                for e in adjacent:
                    w = e.other_vert(v)
                    stack.append((e, w, v) if v == a else (e, v, w))
            loop = next((l for l in edge.link_loops if (l.vert == a) == positive), None)
            if loop:
                for v, w in ((loop.vert, loop.link_loop_prev.vert),
                             (loop.link_loop_next.vert, loop.link_loop_next.link_loop_next.vert)):
                    if not w.select:
                        if v in result and result[v] != w:
                            raise ValueError("No shared slide rail at this corner")
                        result[v] = w
    if len(result) != len({v for e in edges for v in e.verts}):
        raise ValueError("No slide rail on this side")
    return result


def patch_move(bm, mode, offset, amount, adaptive, flatten=True, vertex=False, weld=False):
    edges = {e for e in bm.edges if e.select}
    verts = {v for v in bm.verts if v.select} if vertex else {v for e in edges for v in e.verts}
    if not verts:
        raise ValueError("Select a vertex or edge to move")
    if vertex and len(verts) != 1:
        raise ValueError("Select one vertex")
    faces = {f for v in verts for f in v.link_faces}
    if mode == 'PUSH' and adaptive:
        original = {v: v.co.copy() for f in faces for v in f.verts}
    if mode == 'SLIDE' and vertex:
        v, = verts
        if not v.link_edges:
            raise ValueError("Select a connected vertex")
        w = max((e.other_vert(v) for e in v.link_edges),
                key=lambda w: (w.co-v.co).normalized().dot(Vector(offset)))
        destinations = {v: w}
    elif mode == 'SLIDE':
        destinations = rails(edges, amount >= 0)
    elif mode == 'FREE' or Vector(offset).length_squared > 0:
        for v in verts:
            v.co += Vector(offset)
        if mode == 'PUSH' and vertex and adaptive and weld:
            v, = verts
            dest = next((e.other_vert(v) for e in v.link_edges if e.calc_length() < 1e-6), None)
            if dest is not None:
                bmesh.ops.weld_verts(bm, targetmap={v: dest})
                dest.select_set(True)
                bm.select_history.clear()
                bm.select_history.add(dest)
                verts = {dest}
                faces = set(dest.link_faces)
                original = {w: w.co.copy() for f in faces for w in f.verts}
    else:
        for v in verts:
            v.co += v.normal * amount
    if mode == 'SLIDE':
        if abs(amount) >= 1:
            if not adaptive:
                raise ValueError("Enable topology changes to weld at a slide endpoint")
            verts = set(destinations.values())
            bmesh.ops.weld_verts(bm, targetmap=destinations)
            bm.select_history.clear()
            for dest in verts:
                dest.select_set(True)
            if vertex:
                bm.select_history.add(dest)
            else:
                for e in bm.edges:
                    if all(v in verts for v in e.verts):
                        e.select_set(True)
            faces = {f for v in verts for f in v.link_faces}
            index_mesh(bm)
        else:
            for v, w in destinations.items():
                v.co = v.co.lerp(w.co, abs(amount))
    bm.normal_update()
    if not flatten:
        return
    bent = [f for f in faces if warped(f)]
    if bent and mode == 'PUSH' and adaptive:
        triangles = tessellate(bm, bent)
        co = {v: v.co for v in original}
        for face, tris in triangles.items():
            parts = partition(list(face.verts), tris, co, verts, original=original)
            split_panel(bm, face, parts)
    elif bent:
        relax_planes(bm, [f.index for f in faces], True, pinned=verts)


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
        context.area.header_text_set((error or label) + "   Shift: fine   Enter: confirm   Esc: cancel")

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
                best = 14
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
                if snap and self.adaptive and along >= max(.5*length, length-14):
                    self.factor = 1
                self.offset = w.co-v.co
                v.co = v.co.lerp(w.co, self.factor)
            else:
                self.patch_error = "No visible slide direction"
        elif self.grab_mode == 'SLIDE':
            self.factor = max(-.9999, min(.9999, self.delta.x/200))
            if snap and self.adaptive and abs(self.delta.x) >= 186:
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
        try:
            commit(bm, lambda m: patch_move(m, mode, self.offset, amount, self.adaptive,
                                           vertex=self.vertex, weld=getattr(self,'weld',False)))
        except ValueError:
            if mode not in {'FREE', 'SLIDE'} or (mode == 'SLIDE' and abs(amount) == 1):
                raise
            # Preserve the user's placement if a constrained fit fails.
            # Still reject flipped faces, collapsed edges and invalid fans.
            commit(bm, lambda m: patch_move(m, mode, self.offset, amount, self.adaptive,
                                           flatten=False, vertex=self.vertex), planar_indices=set())
            label = "Slide" if mode == 'SLIDE' else "Free move"
            self.report({'WARNING'}, label + " kept. Some connected faces could not be flattened")

    def cancel(self, context):
        if not getattr(self, 'patch', False):
            return super().cancel(context)
        self.reset_patch()
        self.refresh(context)
        context.area.header_text_set(None)

    def modal(self, context, event):
        if event.type == 'G' and event.value == 'PRESS' and not getattr(event, 'is_repeat', False):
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
        if event.type in {'ESC', 'RIGHTMOUSE', 'WINDOW_DEACTIVATE'}:
            self.cancel(context)
            return {'CANCELLED'}
        if event.type == 'MOUSEMOVE':
            mouse = Vector((event.mouse_x, event.mouse_y))
            self.delta += (mouse-self.last_mouse) * (.1 if event.shift else 1)
            self.last_mouse = mouse
            self.patch_preview(context, getattr(event, 'ctrl', False))
        elif (self.adaptive and (self.grab_mode == 'SLIDE' or self.vertex and self.grab_mode == 'PUSH')
              and event.type in {'LEFT_CTRL', 'RIGHT_CTRL'}):
            self.patch_preview(context, event.value == 'PRESS')
        elif event.value == 'PRESS':
            if (self.grab_mode in {'FREE','PUSH'} and event.type in {'X','Y','Z'}
                    or self.grab_mode == 'PUSH' and event.type == 'D'):
                self.lock = None if self.lock == event.type else event.type
                self.patch_preview(context, event.ctrl)
            elif event.type in {'LEFTMOUSE','RET','NUMPAD_ENTER'}:
                if getattr(self, 'patch_error', ''):
                    self.report({'WARNING'}, self.patch_error)
                    return {'RUNNING_MODAL'}
                self.reset_patch()
                try:
                    self.apply_edit(self.bm)
                except (ValueError, RuntimeError) as exc:
                    self.patch_preview(context)
                    self.patch_status(context, str(exc) + "   Adjust or Esc")
                    self.report({'WARNING'}, str(exc))
                    return {'RUNNING_MODAL'}
                self.refresh(context)
                context.area.header_text_set(None)
                return {'FINISHED'}
        return {'RUNNING_MODAL'}
