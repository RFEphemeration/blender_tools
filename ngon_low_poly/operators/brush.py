"""Edit Mode surface painting. Each stroke is a separate undoable edit."""
from math import cos, sin, tau, radians
import bpy
import bmesh
from bpy_extras import view3d_utils
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from ..geometry.brush import paintable, sculpt
from ..geometry.topology import index_mesh
from ..geometry.transfer import replace_mesh


WHEEL_CONTROLS = {
    'F': ('radius', 'Radius', 0),
    'ONE': ('vertex_ratio', 'Vertices', .05),
    'TWO': ('face_ratio', 'Faces', .05),
    'THREE': ('normal_ratio', 'Directions', .05),
    'FOUR': ('merge_angle', 'Merge angle', radians(2)),
    'FIVE': ('noise', 'Noise', .025),
}


class BrushSettings(bpy.types.PropertyGroup):
    radius: bpy.props.IntProperty(name="Radius", default=80, min=4, max=600, subtype='PIXEL')
    vertex_ratio: bpy.props.FloatProperty(name="Vertices", subtype='FACTOR', default=.75, min=0, max=1)
    face_ratio: bpy.props.FloatProperty(name="Faces", subtype='FACTOR', default=.6, min=0, max=1)
    normal_ratio: bpy.props.FloatProperty(name="Directions", subtype='FACTOR', default=.6, min=0, max=1)
    merge_angle: bpy.props.FloatProperty(name="Merge Angle", subtype='ANGLE', default=radians(15),
                                         min=0, max=radians(80))
    noise: bpy.props.FloatProperty(name="Noise", subtype='FACTOR', default=.2, min=0, max=1,
        description="Maximum displacement as a fraction of the shortest incident edge")
    seed: bpy.props.IntProperty(name="Seed", min=0, default=1)


def footprint(f, center, radius, world, view_direction):
    """Flood the hit surface, stopping at silhouettes and sharp boundaries."""
    pending, seen, weights = [f], set(), {}
    normal_matrix = world.to_3x3().inverted_safe().transposed()
    while pending:
        current = pending.pop()
        if current in seen or not paintable(current):
            continue
        seen.add(current)
        direction = normal_matrix @ current.normal
        if current != f and direction.dot(view_direction) >= 0:
            continue
        distance = (world @ current.calc_center_median() - center).length
        if current != f and distance >= radius:
            continue
        t = min(1, distance / radius) if current != f else 0
        weights[current.index] = 1 - t*t*(3-2*t)
        for edge in current.edges:
            if edge.smooth and not edge.seam:
                pending.extend(other for other in edge.link_faces
                               if other not in seen and other.material_index == f.material_index)
    return weights


def draw_cursor(tool):
    import gpu
    from gpu_extras.batch import batch_for_shader
    if bpy.context.region != tool.region or tool.cursor is None:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    x,y = tool.cursor
    color = (1,.28,.12,.95) if tool.erase else (.13,.85,1,.95)
    gpu.state.blend_set('ALPHA')
    try:
        shader.bind()
        for r, tint in [(tool.settings.radius+1,(0,0,0,.9)),(tool.settings.radius,color)]:
            ring = [(x+r*cos(tau*i/80), y+r*sin(tau*i/80), 0) for i in range(81)]
            shader.uniform_float("color", tint)
            batch_for_shader(shader, 'LINE_STRIP', {"pos": ring}).draw(shader)
    finally:
        gpu.state.blend_set('NONE')


def draw_mask(tool):
    import gpu
    from gpu_extras.batch import batch_for_shader
    if bpy.context.region != tool.region or not tool.painting or not tool.weights:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    positions = [co for index in tool.weights for co in tool.triangles[index]]
    if not positions:
        return
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL')
    try:
        shader.bind()
        shader.uniform_float("color", (.05,.65,1,.4))
        batch_for_shader(shader, 'TRIS', {"pos": positions}).draw(shader)
    finally:
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')


class PlanarBrush(bpy.types.Operator):
    bl_idname = "mesh.ngon_brush"
    bl_label = "Planar Sculpt Brush"
    bl_options = set()

    variation: bpy.props.BoolProperty(name="Facets", default=False)

    @classmethod
    def poll(cls, context):
        return (context.mode == 'EDIT_MESH' and context.area and context.area.type == 'VIEW_3D'
                and len(context.objects_in_mode) == 1)

    def invoke(self, context, event):
        self.mesh = context.edit_object.data
        self.live = bmesh.from_edit_mesh(self.mesh)
        if self.mesh.shape_keys:
            self.report({'WARNING'}, "Shape keys are unsupported")
            return {'CANCELLED'}
        self.settings = context.window_manager.ngon_brush
        self.region = next(r for r in context.area.regions if r.type == 'WINDOW')
        self.view = context.space_data.region_3d
        self.area = context.area
        self.workspace = context.workspace
        self.tool_id = self.workspace.tools.from_space_view3d_mode('EDIT_MESH').idname
        self.manager = context.window_manager
        self.timer = self.manager.event_timer_add(.2, window=context.window)
        self.world = context.edit_object.matrix_world.copy()
        self.inverse = self.world.inverted_safe()
        self.capture()
        self.control = 'F'
        self.cursor = self.last = None
        self.painting = self.erase = False
        self.message = "Paint a region"
        self.handlers = [bpy.types.SpaceView3D.draw_handler_add(fn, (self,), 'WINDOW', stage)
                         for fn, stage in ((draw_cursor,'POST_PIXEL'),(draw_mask,'POST_VIEW'))]
        context.window_manager.modal_handler_add(self)
        self.status()
        return {'RUNNING_MODAL'}

    def capture(self):
        self.base = self.live.copy()
        index_mesh(self.base)
        # The BVH returns a dense polygon slot, not the original face index.
        self.targets = [f for f in self.base.faces if paintable(f)]
        self.tree = BVHTree.FromPolygons([v.co for v in self.base.verts],
                                         [[v.index for v in f.verts] for f in self.targets])
        self.triangles = [[] for _ in self.base.faces]
        for tri in self.base.calc_loop_triangles():
            if paintable(tri[0].face):
                self.triangles[tri[0].face.index].extend(self.world @ loop.vert.co for loop in tri)
        self.weights = {}

    def status(self):
        kind = f"Facets  seed {self.settings.seed}  N: next" if self.variation else "Simplify"
        state = self.message
        key, label, _ = WHEEL_CONTROLS[self.control]
        value = getattr(self.settings, key)
        display = (f"{value}px" if key == 'radius' else
                   f"{value*360/tau:.0f}°" if key == 'merge_angle' else f"{value:.1%}")
        self.workspace.status_text_set(
            f"{kind} | {state} | Alt+wheel: {label} {display}   F/1–4   Release: apply   RMB: discard stroke   Esc: exit")
        self.area.tag_redraw()

    def dab(self, xy):
        origin = view3d_utils.region_2d_to_origin_3d(self.region, self.view, xy)
        ray = view3d_utils.region_2d_to_vector_3d(self.region, self.view, xy)
        hit, _, idx, _ = self.tree.ray_cast(self.inverse @ origin, self.inverse.to_3x3() @ ray)
        if hit is None:
            return
        center = self.world @ hit
        side = view3d_utils.region_2d_to_location_3d(self.region, self.view,
                    (xy.x+self.settings.radius,xy.y), center)
        radius = max((side-center).length, 1e-8)
        for i,w in footprint(self.targets[idx], center, radius, self.world, ray).items():
            if self.erase:
                self.weights.pop(i, None)
            else:
                self.weights[i] = max(w,self.weights.get(i,0))

    def commit_stroke(self):
        if not self.weights:
            return
        trial = self.base.copy()
        try:
            start, end = sculpt(trial, self.weights, self.settings, self.variation)
        except (ValueError, RuntimeError) as exc:
            self.message = str(exc)
            trial.free()
        else:
            self.message = "  ".join(f"{label} {a} -> {b}" for label,a,b in zip("VFN",start,end))
            try:
                replace_mesh(self.live, trial)
                bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=True)
                bpy.ops.ed.undo_push(message=self.bl_label)
            finally:
                trial.free()
            self.base.free()
            self.capture()
        finally:
            self.weights.clear()
            self.status()

    def finish(self):
        for handle in self.handlers:
            bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
        self.handlers = []
        self.manager.event_timer_remove(self.timer)
        self.workspace.status_text_set(None)
        if self.area in bpy.context.screen.areas[:]:
            self.area.tag_redraw()
        self.base.free()
        return {'CANCELLED'}

    def cancel(self, context):
        if self.handlers:
            self.finish()

    def modal(self, context, event):
        try:
            if (context.mode != 'EDIT_MESH' or context.edit_object.data != self.mesh
                    or context.workspace != self.workspace or not self.live.is_valid
                    or self.area not in context.screen.areas[:] or self.area.type != 'VIEW_3D'
                    or self.workspace.tools.from_space_view3d_mode('EDIT_MESH').idname != self.tool_id):
                self.finish()
                return {'CANCELLED', 'PASS_THROUGH'}
            if event.type.startswith('TIMER'):
                return {'PASS_THROUGH'}
            if event.type in {'TAB', 'SPACE', 'F3'} and event.value == 'PRESS':
                self.finish()
                return {'CANCELLED', 'PASS_THROUGH'}
            if self.painting and event.type == 'RIGHTMOUSE':
                return self.discard_stroke()
            if not self.in_view(event) and event.type != 'WINDOW_DEACTIVATE':
                if self.cursor is not None:
                    self.cursor = self.last = None
                    self.area.tag_redraw()
                if event.type in {'LEFTMOUSE','RIGHTMOUSE'} and event.value == 'PRESS':
                    # Let Blender dispatch the same click to its native UI.
                    self.finish()
                    return {'CANCELLED', 'PASS_THROUGH'}
                if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.painting:
                    return self.discard_stroke()
                return {'PASS_THROUGH'}
            return self.handle(event)
        except Exception:
            if self.handlers:
                self.finish()
            raise

    def in_view(self, event):
        # Sidebars and tool shelves can overlap the WINDOW rectangle.
        def contains(r):
            return (r.width > 1 and r.height > 1 and r.x <= event.mouse_x < r.x+r.width
                    and r.y <= event.mouse_y < r.y+r.height)
        return contains(self.region) and not any(
            contains(r) for r in self.area.regions if r.type != 'WINDOW')

    def discard_stroke(self):
        # Painting only updates the mask. The live mesh already contains
        # exactly the previously released strokes.
        self.painting = self.erase = False
        self.last = None
        self.weights.clear()
        self.message = "Stroke discarded. Ready to paint"
        self.status()
        return {'RUNNING_MODAL'}

    def handle(self, event):
        key = event.type
        if key in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE', 'TRACKPADROTATE'} or (
                key in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not event.alt):
            return {'PASS_THROUGH'}
        if key == 'Z' and event.ctrl and event.value == 'PRESS':
            self.finish()
            return {'CANCELLED', 'PASS_THROUGH'}
        if key == 'WINDOW_DEACTIVATE' or (key in {'ESC','RIGHTMOUSE','RET','NUMPAD_ENTER'} and event.value == 'PRESS'):
            return self.finish()
        if key in {'LEFTMOUSE','MOUSEMOVE'}:
            xy = Vector((event.mouse_x-self.region.x, event.mouse_y-self.region.y))
            self.cursor = xy
            self.erase = event.shift
            if key == 'LEFTMOUSE' and event.value == 'PRESS':
                if event.alt:
                    return {'PASS_THROUGH'}
                self.painting = True
                self.last = None
            if self.painting:
                steps = 1 if self.last is None else max(1, int((xy-self.last).length / (self.settings.radius*.3)))
                for i in range(1, steps+1):
                    self.dab(xy if self.last is None else self.last.lerp(xy, i/steps))
                self.last = xy
                if key == 'LEFTMOUSE' and event.value == 'RELEASE':
                    self.painting = False
                    self.commit_stroke()
            self.area.tag_redraw()
        elif key in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and not self.painting:
            step = 1 if key == 'WHEELUPMOUSE' else -1
            control = 'FIVE' if event.ctrl and self.variation else self.control
            prop, _, amount = WHEEL_CONTROLS[control]
            if prop != 'radius':
                setattr(self.settings, prop, getattr(self.settings, prop) + step*amount)
            else:
                self.settings.radius += step * max(2, self.settings.radius//10)
            self.status()
        elif not self.painting and event.value == 'PRESS':
            if key in WHEEL_CONTROLS and (self.variation or key != 'FIVE'):
                self.control = key
                self.status()
            elif self.variation and key in {'N','RIGHT_ARROW','LEFT_ARROW'}:
                self.settings.seed = (self.settings.seed + (-1 if key == 'LEFT_ARROW' or event.shift else 1)) % 2147483647
                self.status()
        return {'RUNNING_MODAL'}
