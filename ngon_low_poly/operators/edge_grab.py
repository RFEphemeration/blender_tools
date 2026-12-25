"""Additional edge grab modes. Each mode starts from the untouched selection."""
import bpy
import bmesh
from bpy_extras.view3d_utils import region_2d_to_location_3d, location_3d_to_region_2d
from mathutils import Vector
from .common import check_mesh
from .planarize import relax_planes
from ..geometry.constraints import warped
from ..geometry.panels import partition
from ..geometry.topology import commit, index_mesh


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


def patch_move(bm, mode, offset, amount, adaptive, flatten=True, vertex=False):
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
        v.co = v.co.lerp(w.co, abs(amount))
    elif mode == 'SLIDE':
        for v, w in rails(edges, amount >= 0).items():
            v.co = v.co.lerp(w.co, abs(amount))
    elif mode == 'FREE':
        for v in verts:
            v.co += Vector(offset)
    else:
        for v in verts:
            v.co += v.normal * amount
    bm.normal_update()
    if not flatten:
        return
    bent = [f for f in faces if warped(f)]
    if bent and mode == 'PUSH' and adaptive:
        triangles = {f: [] for f in bent}
        for tri in bm.calc_loop_triangles():
            if tri[0].face in triangles:
                triangles[tri[0].face].append([loop.vert for loop in tri])
        co = {v: v.co for v in original}
        for face, tris in triangles.items():
            parts = partition(list(face.verts), tris, co, verts, original=original)
            # Insert only the retained diagonals, preserving boundary data.
            panels = [face]
            for part in parts:
                for a, b in zip(part, part[1:] + part[:1]):
                    if bm.edges.get((a, b)) is None:
                        panel = next((p for p in panels if a in p.verts and b in p.verts), None)
                        if panel is None:
                            raise ValueError("Unable to split bent panel")
                        new, _ = bmesh.utils.face_split(panel, a, b)
                        panels.append(new)
    elif bent:
        relax_planes(bm, [f.index for f in faces], True, pinned=verts)


class EdgeGrab:
    vertex = False
    grab_mode: bpy.props.EnumProperty(name="Grab Mode", options={'SKIP_SAVE'}, items=[
        ('PUSH', "Push/Pull", ""), ('SLIDE', "Slide", ""), ('FREE', "Free", "")])
    offset: bpy.props.FloatVectorProperty(name="Free Offset", subtype='TRANSLATION', options={'SKIP_SAVE'})
    factor: bpy.props.FloatProperty(name="Slide Factor", min=-.9999, max=.9999, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.grab_mode = 'PUSH'
        self.patch = False
        if context.area.type != 'VIEW_3D' or (event.ctrl and not self.planar_shortcut):
            return super().invoke(context, event)
        self.mesh = context.edit_object.data
        self.bm = bmesh.from_edit_mesh(self.mesh)
        edges = [e for e in self.bm.edges if e.select]
        if self.vertex:
            selected = [v for v in self.bm.verts if v.select]
            if len(selected) != 1 or not selected[0].link_faces:
                self.report({'WARNING'}, "Select one surface vertex")
                return {'CANCELLED'}
        elif not edges or (len(edges) == 1 and edges[0].is_manifold):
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
        self.edges_selected = {e for e in self.bm.edges if e.select}
        vertices = ([v for v in self.bm.verts if v.select] if self.vertex else
                    {v for e in self.edges_selected for v in e.verts})
        self.coords = {v: v.co.copy() for v in vertices}
        self.directions = {v: v.normal.copy() for v in self.coords}
        scale_edges = vertices[0].link_edges if self.vertex else self.edges_selected
        self.units_per_pixel = sum(e.calc_length() for e in scale_edges)/len(scale_edges)/200
        self.last_mouse = Vector((event.mouse_x, event.mouse_y))
        self.delta = Vector((0, 0))
        self.lock = None
        self.offset = (0, 0, 0)
        self.factor = self.distance = 0
        self.patch_status(context)

    def patch_status(self, context, error=""):
        label = {'PUSH': "Push/Pull   G: slide", 'SLIDE': "Restricted slide   G: free move",
                 'FREE': "Free move   X/Y/Z: axis   Confirm to planarize"}[self.grab_mode]
        context.area.header_text_set((error or label) + "   Shift: fine   Enter: confirm   Esc: cancel")

    def reset_patch(self):
        for v, p in self.coords.items():
            v.co = p
        self.bm.normal_update()

    def patch_preview(self, context):
        self.reset_patch()
        self.patch_error = ""
        if self.grab_mode == 'FREE':
            world = context.edit_object.matrix_world
            region = next(r for r in context.area.regions if r.type == 'WINDOW')
            view = context.region_data or context.space_data.region_3d
            center = world @ (sum(self.coords.values(), Vector()) / len(self.coords))
            origin = Vector((region.width/2, region.height/2))
            def project(p):
                return region_2d_to_location_3d(region, view, p, center)
            offset = world.to_3x3().inverted_safe() @ (project(origin+self.delta)-project(origin))
            if self.lock:
                axis = 'XYZ'.index(self.lock)
                offset = Vector(tuple(offset[i] if i == axis else 0 for i in range(3)))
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
                self.offset = w.co-v.co
                v.co = v.co.lerp(w.co, self.factor)
            else:
                self.patch_error = "No visible slide direction"
        elif self.grab_mode == 'SLIDE':
            self.factor = max(-.9999, min(.9999, self.delta.x/200))
            if self.factor:
                try:
                    for v, w in rails(self.edges_selected, self.factor > 0).items():
                        v.co = v.co.lerp(w.co, abs(self.factor))
                except ValueError as exc:
                    self.patch_error = str(exc) + "   G: free move"
        else:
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
                                           vertex=self.vertex))
        except ValueError:
            if mode not in {'FREE', 'SLIDE'}:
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
            if self.grab_mode != 'FREE':
                mode = 'SLIDE' if self.grab_mode == 'PUSH' else 'FREE'
                self.cancel(context)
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
            self.patch_preview(context)
        elif event.value == 'PRESS':
            if self.grab_mode == 'FREE' and event.type in {'X','Y','Z'}:
                self.lock = None if self.lock == event.type else event.type
                self.patch_preview(context)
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
