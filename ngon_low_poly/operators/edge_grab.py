"""Additional edge grab modes. Each mode starts from the untouched selection."""
from functools import lru_cache
import bpy
import json
import bmesh
from .projection import DragView, cursor_offset
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import normal, tessellate_polygon
from . import gesture
from .common import check_mesh, refresh_coordinates
from ..geometry.constraints import warped
from ..geometry.grab import bounded_free_offset, commit_grab, grab_selection, rails, slide_endpoint, slide_position
from ..geometry.topology import index_mesh
from ..geometry.transfer import replace_mesh


@lru_cache(maxsize=256)
def plane_items(indices):
    # Keep strings alive for Blender. Indices refer to the pre-edit mesh.
    return [('NONE', "Off", "", 0)] + [
        (f"F{i}", f"Face {i}", "", int(i)+1) for i in indices.split()]


def plane_options(op, context):
    return plane_items(op.plane_ids)


def plane_axes(normal):
    """U follows projected local X (Y near the X pole), V completes the frame."""
    ref = Vector((1,0,0) if abs(normal.x) < .999 else (0,1,0))
    v = normal.cross(ref).normalized()
    return v.cross(normal).normalized(), v


def draw_plane(region, outline, triangles, color):
    """Draw the original constraint even if a preview has hidden its source."""
    if bpy.context.region != region:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    blend, depth = gpu.state.blend_get(), gpu.state.depth_test_get()
    try:
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        shader.bind()
        if triangles:
            shader.uniform_float("color", (*color, .28))
            batch_for_shader(shader, 'TRIS', {"pos": outline}, indices=triangles).draw(shader)
        shader.uniform_float("color", (*color, 1.))
        batch_for_shader(shader, 'LINE_STRIP', {"pos": outline + outline[:1]}).draw(shader)
    finally:
        gpu.state.depth_test_set(depth)
        gpu.state.blend_set(blend)


class PlanePicker:
    plane_ids: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    plane_face: bpy.props.EnumProperty(name="Face Plane (Alt)", items=plane_options,
                                       options={'SKIP_SAVE'})
    plane_u: bpy.props.FloatProperty(name="Offset U", subtype='DISTANCE', options={'SKIP_SAVE'})
    plane_v: bpy.props.FloatProperty(name="Offset V", subtype='DISTANCE', options={'SKIP_SAVE'})

    def capture_planes(self, context, common, center):
        # Favor the active panel, otherwise start with the most
        # face-on incident plane. Freeze normals before any previews.
        view = DragView(context) if getattr(context, 'region_data', None) or hasattr(context.area, 'regions') else None
        depth = view.matrix.inverted_safe().col[2] if view else Vector((0,0,1,0))
        ray = (depth.xyz - center * depth.w).normalized()
        def priority(f):
            facing = abs(f.normal.dot(ray))
            return (facing < .001, f != self.bm.faces.active, -facing, f.index)
        faces = sorted((f for f in common if not f.hide), key=priority)
        self.plane_ids = ' '.join(str(f.index) for f in faces)
        self.plane_face = 'NONE'
        self.alt = False
        self.planes = [(f.index, f.normal.copy()) for f in faces]
        self.plane_rings = [[v.co.copy() for v in f.verts] for f in faces]
        # Exclude unrelated surfaces before casting so a foreground island
        # cannot mask a valid hit. Freeze visibility before preview hides it.
        sources = set(faces)
        sources.update(f for f in self.bm.faces if f.select and not f.hide)
        pending = list(sources)
        while pending:
            for edge in pending.pop().edges:
                if edge.hide:
                    continue
                for neighbor in edge.link_faces:
                    if not neighbor.hide and neighbor not in sources:
                        sources.add(neighbor)
                        pending.append(neighbor)
        self.plane_sources = sorted(sources, key=lambda f: f.index)
        ids = {}
        polygons = [[ids.setdefault(v, len(ids)) for v in f.verts] for f in self.plane_sources]
        self.plane_tree = BVHTree.FromPolygons([v.co for v in ids], polygons)

    def reference_plane(self, hit):
        if hit is None:
            return 0
        # The filtered BVH returns a polygon slot, not a BMesh face index.
        face = self.plane_sources[hit]
        hit = face.index
        for i, (index, _) in enumerate(self.planes):
            if index == hit:
                return i
        # Only add the chosen reference to F9, not every face in the mesh.
        # Coordinate-only previews can already have moved a shared corner.
        original = self.coords if getattr(self, 'patch', False) else getattr(self, 'original', {})
        ring = [original[v].copy() if v in original else v.co.copy() for v in face.verts]
        self.plane_rings.append(ring)
        self.planes.append((hit, normal(ring)))
        self.plane_ids += f" {hit}"
        return len(self.planes) - 1

    def pick_plane(self, context, event):
        self.clear_highlight()
        self.alt = event.value == 'PRESS'
        if self.alt:
            mouse = Vector((event.mouse_x, event.mouse_y))
            view = DragView(context)
            hit = view.pick_plane(self.plane_tree, mouse)
            self.plane_fallback = hit is None
            self.plane_index = self.reference_plane(hit)
            self.plane_face = f"F{self.planes[self.plane_index][0]}"
            self.highlight_ring(view, self.plane_rings[self.plane_index], self.plane_fallback)
        else:
            self.plane_face = 'NONE'

    def highlight_ring(self, view, ring, fallback=False):
        if not bpy.app.background:
            color = (1., .48, .04) if fallback else (.02, .82, 1.)
            triangles = tessellate_polygon([ring]) if len(ring) >= 3 else []
            args = (view.region, [view.world @ p for p in ring], triangles, color)
            self.highlight = bpy.types.SpaceView3D.draw_handler_add(draw_plane, args, 'WINDOW', 'POST_VIEW')
            view.region.tag_redraw()

    def clear_highlight(self):
        if getattr(self, 'highlight', None) is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.highlight, 'WINDOW')
            self.highlight = None

    def plane_label(self):
        suffix = " (fallback)" if self.plane_fallback else ""
        return f"Face {self.planes[self.plane_index][0]}{suffix}"

    def store_plane_offset(self, offset):
        u, v = plane_axes(self.planes[self.plane_index][1])
        self.plane_u, self.plane_v = u.dot(offset), v.dot(offset)
        return u*self.plane_u + v*self.plane_v


class EdgeGrab(PlanePicker):
    preview_repairs = False
    vertex = False
    grab_mode: bpy.props.EnumProperty(name="Grab Mode", options={'SKIP_SAVE'}, items=[
        ('PUSH', "Push/Pull", ""), ('SLIDE', "Slide", ""), ('FREE', "Free", "")])
    offset: bpy.props.FloatVectorProperty(name="Free Offset", subtype='TRANSLATION', options={'SKIP_SAVE'})
    factor: bpy.props.FloatProperty(name="Slide Factor", min=-1, max=1, options={'SKIP_SAVE'})

    slide_data: bpy.props.StringProperty(options={'HIDDEN','SKIP_SAVE'})
    extend: bpy.props.BoolProperty(name="Extend Rails", options={'SKIP_SAVE'})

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
            elif not getattr(self, 'slide_data', ''):
                layout.prop(self, "extend")
            return
        # Blender rebuilds the redo panel from registered operator properties.
        if getattr(self, 'plane_ids', ''):
            layout.prop(self, "plane_face")
            if self.plane_face != 'NONE':
                layout.prop(self, "plane_u")
                layout.prop(self, "plane_v")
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
        elif not edges or (self.single_edge and not getattr(self, 'planar_shortcut', False)):
            self.last_mouse = Vector((event.mouse_x, event.mouse_y))
            return super().invoke(context, event)
        try:
            check_mesh(self.mesh, self.bm)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        slide = not self.vertex and getattr(self, 'planar_shortcut', False)
        self.start_patch(context, event, 'SLIDE' if slide else 'PUSH')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def start_patch(self, context, event, mode):
        index_mesh(self.bm)
        self.number_text = ""
        self.alt = mode == 'SLIDE' and getattr(event, 'alt', False)
        self.plane_face = 'NONE'
        self.plane_ids = ''
        self.extend = False
        self.rail_side = None
        self.held_paths = None
        self.slide_data = ''
        self.rail = None
        self.planes = []
        self.plane_index = 0
        self.free_origin = Vector()
        self.patch = True
        self.patch_error = ""
        self.grab_mode = mode
        self.weld = False
        self.limit_snapshot = None
        self.slide_warning = ""
        self.capture_patch()
        if mode == 'PUSH':
            common = set.intersection(*(set(v.link_faces) for v in self.coords))
            if self.patch_faces:
                self.capture_planes(context, common or self.patch_faces,
                                    sum(self.coords.values(), Vector()) / len(self.coords))
        self.last_mouse = Vector((event.mouse_x, event.mouse_y))
        self.delta = Vector((0, 0))
        self.lock = None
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

    def next_mode(self):
        order = ('PUSH', 'SLIDE', 'FREE') if getattr(self, 'vertex', False) else ('SLIDE', 'PUSH', 'FREE')
        return order[(order.index(self.grab_mode) + 1) % len(order)]

    def patch_readout(self):
        hint = "   G: " + {'FREE': 'free move', 'PUSH': 'push/pull', 'SLIDE': 'slide'}[EdgeGrab.next_mode(self)]
        if self.grab_mode == 'SLIDE':
            label = f"Slide {self.factor:+.1%}"
            if getattr(self, 'weld', False):
                label += '   Weld on confirm'
            elif getattr(self, 'extend', False):
                label += "   Extending"
            elif self.adaptive and getattr(self, 'slide_data', ''):
                label += '   Ctrl: snap'
            elif self.adaptive:
                endpoint = slide_endpoint(getattr(self, "vertex", False), self.factor)
                label += "   Weld on confirm" if endpoint else "   Ctrl: snap"
            label += "   Alt: extend" if getattr(self, "vertex", False) else "   Alt: reselect rails"
            if not getattr(self, "vertex", False):
                label += "   P: full preview " + ("on" if EdgeGrab.preview_repairs else "off")
            return label + hint
        if getattr(self, "alt", False) and self.planes:
            return f"{self.plane_label()}   Release Alt to pick another face"
        if self.lock == 'D':
            value = f"Normal {self.distance:+.5g}"
        elif self.lock:
            value = f"Local {self.lock} {self.offset['XYZ'.index(self.lock)]:+.5g}"
        else:
            value = f"View {Vector(self.offset).length:.5g}"
        if self.grab_mode == 'FREE':
            return f"Free move   {value}   X/Y/Z: local" + hint
        label = f"Push/pull   {value}"
        if self.vertex and self.adaptive and not self.lock:
            label += "   Weld on confirm" if self.weld else "   Ctrl: snap vertex/edge"
        if self.planes:
            label += "   Alt: face under cursor"
        return label + "   X/Y/Z: local   D: normal" + hint

    def patch_status(self, context):
        label = self.patch_readout()
        if self.limit_snapshot is not None and self.grab_mode == 'FREE':
            label = "Planar limit   " + label
        if self.slide_warning:
            label = self.slide_warning + "   " + label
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

    def refresh(self, context):
        if not getattr(self, 'patch', False):
            return super().refresh(context)
        # Confirming a grab may relax neighbors outside the preview ring.
        self.bm.normal_update()
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=self.adaptive)
        context.area.tag_redraw()

    def refresh_patch(self, context, replaced):
        refresh_coordinates(context, self.mesh, self.bm, self.patch_faces,
                            self.patch_vertices, replaced=replaced)

    def patch_preview(self, context, snap=False):
        replaced = self.reset_patch()
        self.slide_warning = ""
        self.patch_error = ""
        self.weld = False
        try:
            if gesture.incomplete(self.number_text):
                raise ValueError("Enter a value")
            value = float(self.number_text) if self.number_text else None
            self.place_patch(context, snap and value is None, value)
        except ValueError as exc:
            self.patch_error = str(exc)
        if (EdgeGrab.preview_repairs and self.grab_mode == 'SLIDE' and not self.vertex
                and not self.patch_error and any(v.co != p for v,p in self.coords.items())):
            self.reset_patch()
            self.bm.normal_update()
            self.limit_snapshot = self.bm.copy()
            try:
                self.apply_edit(self.bm)
            except (ValueError, RuntimeError) as exc:
                self.reset_patch()
                self.patch_error = str(exc)
            self.refresh(context)
        else:
            self.refresh_patch(context, replaced)
        self.patch_status(context)

    def place_patch(self, context, snap, value):
        if self.grab_mode == 'SLIDE' and value is not None:
            if value > 1 or value < (-100 if self.vertex else -1):
                raise ValueError("Use -100 to 1" if self.vertex else "Use -1 to 1")
            if slide_endpoint(self.vertex, value) and not self.adaptive:
                raise ValueError("Enable topology changes to weld at 1")
        if self.alt and self.planes:
            center = sum(self.coords.values(), Vector()) / len(self.coords)
            normal = self.planes[self.plane_index][1]
            offset = DragView(context).plane_offset(center, self.delta, normal)
            if value and not offset.length_squared:
                raise ValueError("Drag to set the direction")
            self.offset = self.store_plane_offset(offset if value is None else offset.normalized() * value)
            self.distance = 0
            for v in self.coords:
                v.co += Vector(self.offset)
        elif self.grab_mode == 'FREE' or (self.grab_mode == 'PUSH' and self.lock != 'D'):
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
                other = DragView(context).snap_contact(v, self.delta)
                if other is not None:
                    offset = other - center
                    self.weld = True
            self.distance = 0
            self.offset = offset
            for v in self.coords:
                v.co += offset
        elif self.grab_mode == 'SLIDE' and self.vertex:
            v, = self.coords
            if value is not None and not self.delta.length_squared:
                raise ValueError("Point toward a slide edge")
            other, factor = DragView(context).slide(
                v, self.delta, snap and self.adaptive, extend=self.alt,
                rail=self.rail if self.alt else None)
            self.rail = other if self.delta.length_squared or self.alt and self.rail else None
            self.factor = factor if value is None else value
            self.offset = other.co - v.co
            v.co = slide_position(v.co, other.co, self.factor)
        elif self.grab_mode == 'SLIDE' and value is None and len(self.edges_selected) > 1:
            self.slide_edges(context, snap)
        elif self.grab_mode == 'SLIDE':
            self.slide_data = ''
            self.factor = max(-.9999, min(.9999, self.delta.x/gesture.SLIDE_PIXELS))
            if value is not None:
                self.factor = value
            elif snap and self.adaptive and abs(self.delta.x) >= gesture.SLIDE_PIXELS - gesture.SNAP_PIXELS:
                self.factor = 1 if self.delta.x > 0 else -1
            self.extend = False
            if self.factor:
                if value is None:
                    if self.rail_side is None or self.alt:
                        self.rail_side = self.factor > 0
                    self.extend = self.rail_side != (self.factor > 0)
                    if self.extend:
                        amount = min(1., abs(self.delta.x/gesture.SLIDE_PIXELS))
                        self.factor = amount if self.rail_side else -amount
                along = -abs(self.factor) if self.extend else abs(self.factor)
                try:
                    for v, w in rails(self.edges_selected, self.factor > 0).items():
                        v.co = slide_position(v.co, w.co, along)
                except ValueError as exc:
                    self.rail_side = None
                    self.patch_error = str(exc) + "   G: push/pull"
        else:
            self.offset = (0, 0, 0)
            self.distance = self.delta.x * self.units_per_pixel if value is None else value
            for v in self.coords:
                v.co += self.directions[v] * self.distance

    def slide_edges(self, context, snap):
        from .slide_paths import screen_rails, project_paths, snap_paths
        view = DragView(context)
        # Restoring a topology preview replaces BMesh elements, but preserves indices.
        if self.held_paths and not self.alt:
            paths = {self.bm.verts[i]: self.bm.verts[j] for i,j in self.held_paths}
        else:
            paths = screen_rails(view, self.edges_selected, self.delta)
            if self.delta.length_squared:
                self.held_paths = [(v.index,w.index) for v,w in paths.items()]
        factors = project_paths(view, paths, self.delta, extend=True)
        region = view.region
        cursor = self.last_mouse - view.size - Vector((getattr(region,'x',0),getattr(region,'y',0)))
        self.weld = bool(snap and self.adaptive and snap_paths(
            view, self.edges_selected, paths, factors, cursor, extend=True))
        self.extend = any(t < 0 for t in factors.values())
        self.factor = max(map(abs,factors.values()))
        self.slide_data = json.dumps([self.factor, self.weld,
                                     [(v.index, paths[v].index, t) for v,t in factors.items()]])
        for v, t in factors.items():
            v.co = slide_position(v.co, paths[v].co, t)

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
                                 vertex=self.vertex, weld=False, minimum=self.minimum_width())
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

    def minimum_width(self):
        return getattr(bpy.context.window_manager, 'ngon_min_width', 0.) if self.adaptive else 0.

    def apply_edit(self, bm):
        mode = getattr(self, 'grab_mode', 'PUSH')
        constrained = mode == 'PUSH' and getattr(self, 'plane_face', 'NONE') != 'NONE'
        if constrained:
            index = int(self.plane_face[1:])
            if not 0 <= index < len(bm.faces):
                raise ValueError("The reference face is unavailable")
            face = bm.faces[index]
            face.normal_update()
            u, v = plane_axes(face.normal)
            self.offset = u*self.plane_u + v*self.plane_v
            self.distance = 0
            self.weld = False
        if mode == 'PUSH' and not self.vertex:
            edges = [e for e in bm.edges if e.select]
            if len(edges) == 1 and edges[0].is_manifold:
                if constrained:
                    self.direction = 'VIEW'
                    self.distance = Vector(self.offset).length
                return super().apply_edit(bm)
        amount = self.factor if mode == 'SLIDE' else self.distance
        positions = None
        weld = getattr(self, 'weld', False)
        if mode == 'SLIDE' and not self.vertex and getattr(self, 'slide_data', ''):
            scale, snapped, paths = json.loads(self.slide_data)
            selected = {v.index for e in bm.edges if e.select for v in e.verts}
            if ({i for i,j,t in paths} != selected or any(
                    not 0 <= j < len(bm.verts) or not bm.edges.get((bm.verts[i],bm.verts[j]))
                    for i,j,t in paths)):
                raise ValueError("Slide rails have changed")
            ratio = self.factor/scale if scale else 0.
            positions = {i:slide_position(bm.verts[i].co, bm.verts[j].co, t*ratio)
                         for i,j,t in paths}
            weld = snapped and abs(ratio-1.) < 1e-6
        if not commit_grab(bm, mode, self.offset, amount, self.adaptive, positions=positions,
                           vertex=self.vertex, weld=weld,
                           minimum=self.minimum_width(),
                           extend=mode == 'SLIDE' and not self.vertex and getattr(self, 'extend', False)):
            label = "Slide" if mode == 'SLIDE' else "Free move"
            _, _, faces = grab_selection(bm, self.vertex)
            count = sum(warped(f) for f in faces)
            if count:
                detail = "1 connected face is" if count == 1 else f"{count} connected faces are"
                if mode == 'SLIDE' and getattr(self, 'limit_snapshot', None) is not None:
                    self.slide_warning = f"{detail} non-planar"
                else:
                    self.report({'WARNING'}, f"{label} kept. {detail} non-planar")

    def cancel(self, context):
        self.clear_highlight()
        if not getattr(self, 'patch', False):
            return super().cancel(context)
        self.reset_patch()
        self.refresh(context)
        context.area.header_text_set(None)

    def modal(self, context, event):
        result = None
        try:
            result = self.grab_modal(context, event)
            return result
        finally:
            if not result or 'RUNNING_MODAL' not in result:
                self.clear_highlight()

    def grab_modal(self, context, event):
        if event.type == 'G' and gesture.pressed(event):
            mode = self.next_mode()
            self.cancel(context)
            if mode == 'PUSH' and self.single_edge:
                self.patch = False
                self.grab_mode = mode
                self.last_mouse = Vector((event.mouse_x, event.mouse_y))
                return self.start_plane_drag(context, event)
            self.start_patch(context, event, mode)
            return {'RUNNING_MODAL'}
        if not self.patch:
            result = super().modal(context, event)
            if result == {'FINISHED'} and getattr(self, 'alt', False):
                # Record the accepted distance after clamping or numeric entry.
                self.store_plane_offset(self.move_axis() * self.distance)
            return result
        if event.type in gesture.CANCEL:
            self.cancel(context)
            return {'CANCELLED'}
        if (self.grab_mode == 'SLIDE' and not self.vertex and event.type == 'P'
                and gesture.pressed(event)):
            EdgeGrab.preview_repairs = not EdgeGrab.preview_repairs
            self.patch_preview(context, gesture.snap_held(event))
            return {'RUNNING_MODAL'}
        if self.planes or self.grab_mode == 'SLIDE':
            if event.type in {'LEFT_ALT', 'RIGHT_ALT'}:
                if self.planes:
                    self.pick_plane(context, event)
                else:
                    self.alt = event.value == 'PRESS'
                self.patch_preview(context, gesture.snap_held(event))
                return {'RUNNING_MODAL'}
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
            if self.number_text and (self.lock and not self.alt or self.grab_mode == 'SLIDE' and not self.vertex):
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
                    if self.slide_warning:
                        self.report({'WARNING'}, "Slide kept. " + self.slide_warning)
                    context.area.header_text_set(None)
                    return {'FINISHED'}
                if all(v.co == p for v, p in self.coords.items()):
                    self.cancel(context)
                    return {'CANCELLED'}
                snapped = self.weld or (not self.extend and slide_endpoint(self.vertex, self.factor))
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
