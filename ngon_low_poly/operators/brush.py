"""Edit Mode surface painting. Every variation starts at the same snapshot."""
from math import cos, sin, tau, radians
import bpy
import bmesh
from bpy_extras import view3d_utils
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from .common import check_mesh
from ..geometry.brush import sculpt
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
        if current in seen:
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
    bl_options = {'UNDO', 'BLOCKING'}

    variation: bpy.props.BoolProperty(name="Facets", default=False)

    @classmethod
    def poll(cls, context):
        return (context.mode == 'EDIT_MESH' and context.area and context.area.type == 'VIEW_3D'
                and len(context.objects_in_mode) == 1)

    def invoke(self, context, event):
        self.mesh = context.edit_object.data
        self.live = bmesh.from_edit_mesh(self.mesh)
        try:
            check_mesh(self.mesh, self.live)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.settings = context.window_manager.ngon_brush
        self.region = next(r for r in context.area.regions if r.type == 'WINDOW')
        self.view = context.space_data.region_3d
        self.area = context.area
        self.world = context.edit_object.matrix_world.copy()
        self.inverse = self.world.inverted_safe()
        self.base = self.live.copy()
        index_mesh(self.base)
        self.tree = BVHTree.FromBMesh(self.base)
        self.triangles = [[] for _ in self.base.faces]
        for tri in self.base.calc_loop_triangles():
            self.triangles[tri[0].face.index].extend(self.world @ loop.vert.co for loop in tri)
        self.weights = {}
        self.control = 'F'
        self.history = []
        self.cursor = self.last = self.result = None
        self.painting = self.erase = self.original = self.changed = False
        self.message = "Paint a region"
        self.handlers = [bpy.types.SpaceView3D.draw_handler_add(fn, (self,), 'WINDOW', stage)
                         for fn, stage in ((draw_cursor,'POST_PIXEL'),(draw_mask,'POST_VIEW'))]
        context.window_manager.modal_handler_add(self)
        self.status()
        return {'RUNNING_MODAL'}

    def status(self):
        kind = f"Facets  seed {self.settings.seed}  N: next" if self.variation else "Simplify"
        state = "Original" if self.original else self.message
        key, label, _ = WHEEL_CONTROLS[self.control]
        value = getattr(self.settings, key)
        display = (f"{value}px" if key == 'radius' else
                   f"{value*360/tau:.0f}°" if key == 'merge_angle' else f"{value:.1%}")
        self.area.header_text_set(
            f"{kind} | {state} | Wheel: {label} {display}   F/1–4   Shift: erase   Tab: compare   Enter: apply   Esc: cancel")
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
        for i,w in footprint(self.base.faces[idx], center, radius, self.world, ray).items():
            if self.erase:
                self.weights.pop(i, None)
            else:
                self.weights[i] = max(w,self.weights.get(i,0))

    def display(self, mesh):
        replace_mesh(self.live, mesh)
        self.changed = mesh is not self.base
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=True)

    def preview(self):
        if self.result is not None:
            self.result.free()
            self.result = None
        self.original = False
        self.message = "Paint a region"
        if self.weights:
            trial = self.base.copy()
            try:
                start, end = sculpt(trial, self.weights, self.settings, self.variation)
                self.message = "  ".join(f"{label} {a} → {b}" for label,a,b in zip("VFN",start,end))
                self.result = trial
            except (ValueError, RuntimeError) as exc:
                trial.free()
                self.message = str(exc)
        if self.result is not None:
            self.display(self.result)
        elif self.changed:
            self.display(self.base)
        self.status()

    def finish(self, accept):
        for handle in self.handlers:
            bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
        self.handlers = []
        self.area.header_text_set(None)
        self.area.tag_redraw()
        try:
            if accept and not self.changed:
                self.display(self.result)
            elif not accept and self.changed and self.live.is_valid:
                self.display(self.base)
        finally:
            if self.result is not None:
                self.result.free()
            self.base.free()
        return {'FINISHED'} if accept else {'CANCELLED'}

    def cancel(self, context):
        if self.handlers:
            self.finish(False)

    def modal(self, context, event):
        try:
            return self.handle(event)
        except Exception:
            if self.handlers:
                self.finish(False)
            raise

    def handle(self, event):
        key = event.type
        if key in {'ESC','RIGHTMOUSE','WINDOW_DEACTIVATE'}:
            return self.finish(False)
        if key in {'RET','NUMPAD_ENTER'} and event.value == 'PRESS':
            if self.painting:
                self.painting = False
                self.preview()
            if self.result is not None:
                return self.finish(True)
        if key in {'LEFTMOUSE','MOUSEMOVE'}:
            xy = Vector((event.mouse_x-self.region.x, event.mouse_y-self.region.y))
            self.cursor = xy
            self.erase = event.shift
            if key == 'LEFTMOUSE' and event.value == 'PRESS':
                self.history = self.history[-15:] + [self.weights.copy()]
                self.painting = True
                self.last = None
                if self.changed:
                    self.display(self.base)
                self.original = False
            if self.painting:
                steps = 1 if self.last is None else max(1, int((xy-self.last).length / (self.settings.radius*.3)))
                for i in range(1, steps+1):
                    self.dab(xy if self.last is None else self.last.lerp(xy, i/steps))
                self.last = xy
                if key == 'LEFTMOUSE' and event.value == 'RELEASE':
                    self.painting = False
                    self.preview()
            self.area.tag_redraw()
        elif key in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and not self.painting:
            step = 1 if key == 'WHEELUPMOUSE' else -1
            control = 'FIVE' if event.ctrl and self.variation else self.control
            prop, _, amount = WHEEL_CONTROLS[control]
            if prop != 'radius':
                setattr(self.settings, prop, getattr(self.settings, prop) + step*amount)
                self.preview()
            else:
                self.settings.radius += step * max(2, self.settings.radius//10)
            self.status()
        elif not self.painting and event.value == 'PRESS':
            if key in WHEEL_CONTROLS and (self.variation or key != 'FIVE'):
                self.control = key
                self.status()
            elif key == 'TAB' and self.result is not None:
                self.original = not self.original
                self.display(self.base if self.original else self.result)
                self.status()
            elif self.variation and key in {'N','RIGHT_ARROW','LEFT_ARROW'}:
                self.settings.seed = (self.settings.seed + (-1 if key == 'LEFT_ARROW' or event.shift else 1)) % 2147483647
                self.preview()
            elif key == 'Z' and event.ctrl and self.history:
                self.weights = self.history.pop()
                self.preview()
        return {'RUNNING_MODAL'}
