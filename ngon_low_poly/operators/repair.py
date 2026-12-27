"""Offer an explicit, local repair when a transform cannot start."""
import bpy
import bmesh
from ..geometry.topology import index_mesh


class IslandProblem(ValueError):
    def __init__(self, active, message):
        super().__init__(message)
        self.seed = active.index


def inspect_island(bm, seed):
    from .island_preview import island
    index_mesh(bm)
    if not 0 <= seed < len(bm.faces):
        raise ValueError("The original island changed")
    faces = island(bm.faces[seed])
    edges = {e for f in faces for e in f.edges}
    bad = {e for e in edges if len(e.link_faces) > 2}
    issues = bad | {e for e in edges if e.is_manifold and not e.is_contiguous}
    issues.update(e for e in edges if any(not v.is_manifold for v in e.verts)
                  and not e.is_manifold)
    if not issues:
        issues = {e for e in edges if any(not v.is_manifold for v in e.verts)}
    visible = [e for e in issues if not e.hide]
    if not bad:
        return visible, None
    candidates = [f for f in next(iter(bad)).link_faces
                  if not f.hide and not f.select and f.index != seed
                  and bad.issubset(f.edges)
                  and all(len(e.link_faces) in (1,3) and not e.hide and not e.select
                          and not e.seam and e.smooth for e in f.edges)
                  and all(not v.hide and not v.select for v in f.verts)]
    if len(candidates) != 1:
        return visible, None
    candidate, = candidates
    trial = bm.copy()
    try:
        index_mesh(trial)
        source = trial.faces[seed]
        bmesh.ops.delete(trial, geom=[trial.faces[candidate.index]], context='FACES')
        result = island(source)
        if len(result) != len(faces)-1 or any(not e.is_contiguous or not e.is_manifold
                for g in result for e in g.edges) or any(not v.is_manifold for g in result for v in g.verts):
            return visible, None
    finally:
        trial.free()
    return visible, candidate


def offer_repair(context, problem):
    if not isinstance(problem, IslandProblem) or bpy.app.background or not context.area:
        return False
    bm = bmesh.from_edit_mesh(context.edit_object.data)
    seed = problem.seed
    edges, face = inspect_island(bm, seed)
    if not edges:
        return False
    number = face.index if face else -1
    message = str(problem).split(". ")[0]

    def draw(menu, ctx):
        layout = menu.layout
        layout.label(text=message, icon='ERROR')
        if number >= 0:
            action = layout.operator(RepairIsland.bl_idname, text=f"Remove extra face {number} and loose edges")
            action.seed, action.remove = seed, number
        action = layout.operator(RepairIsland.bl_idname, text="Select problem edges")
        action.seed, action.remove = seed, -1

    context.window_manager.popup_menu(draw, title="Repair mesh island?")
    return True


class RepairIsland(bpy.types.Operator):
    bl_idname = "mesh.ngon_repair_island"
    bl_label = "Repair Planar Mesh Island"
    bl_options = {'UNDO', 'INTERNAL'}
    seed: bpy.props.IntProperty(default=-1, options={'HIDDEN','SKIP_SAVE'})
    remove: bpy.props.IntProperty(default=-1, options={'HIDDEN','SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and len(context.objects_in_mode) == 1

    def execute(self, context):
        mesh = context.edit_object.data
        bm = bmesh.from_edit_mesh(mesh)
        try:
            edges, face = inspect_island(bm, self.seed)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        if self.remove >= 0:
            if face is None or face.index != self.remove:
                self.report({'WARNING'}, "No unique repair for this island")
                return {'CANCELLED'}
            bmesh.ops.delete(bm, geom=[face], context='FACES')
            self.report({'INFO'}, "Removed extra face. Retry your transform")
        elif edges:
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.mesh.select_mode(type='EDGE')
            for edge in edges:
                edge.select_set(True)
            bm.select_flush_mode()
        else:
            return {'CANCELLED'}
        bmesh.update_edit_mesh(mesh, loop_triangles=True, destructive=self.remove >= 0)
        return {'FINISHED'}
