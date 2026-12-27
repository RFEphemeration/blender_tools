import bpy
import bmesh
from .common import MeshEdit, corner
from .vertex_slide import slide
from ..geometry.topology import commit
from ..geometry.grab import weld_selection
from ..geometry.limits import PLANAR


def merge_pair(bm):
    verts = [v for v in bm.verts if v.select]
    active = bm.select_history.active
    if len(verts) != 2 or active not in verts or not bm.edges.get(verts):
        raise ValueError("Select two adjacent vertices, destination last")
    verts.remove(active)
    return verts[0].index, active.index


def rip_edges(face, vertex):
    external = [e for e in vertex.link_edges if e not in face.edges]
    if len(external) < 2 or not all(e.is_manifold for e in vertex.link_edges):
        raise ValueError("Rip needs a closed corner with four or more edges")
    return external


def rip(mesh, i, j, distance):
    face, vertex = mesh.faces[i], mesh.verts[j]
    external = rip_edges(face, vertex)
    # Insert a stationary corner on the external edges. Welding the copies
    # leaves a single new edge along which the original corner can slide.
    copies = [bmesh.utils.edge_split(e, vertex, 0.0)[1] for e in external]
    bmesh.ops.pointmerge(mesh, verts=copies, merge_co=vertex.co.copy())
    mesh.normal_update()
    slide(mesh, face, vertex, distance)


class VertexMerge(MeshEdit, bpy.types.Operator):
    bl_idname = 'mesh.ngon_merge_vertices'
    bl_label = "Merge Vertices"
    destination: bpy.props.EnumProperty(name="Merge", items=[
        ('LAST', "At Last", "Keep the active vertex"),
        ('CENTER', "At Center", "Use the average of the selected positions")])

    def invoke(self, context, event):
        def draw(menu, context):
            menu.layout.operator_context = 'EXEC_DEFAULT'
            for key, label in [('LAST', "At Last"), ('CENTER', "At Center")]:
                menu.layout.operator("mesh.ngon_merge_vertices", text=label).destination = key
        context.window_manager.popup_menu(draw, title="Merge")
        return {'CANCELLED'}

    def apply_edit(self, bm):
        from mathutils import Vector
        from ..geometry.constraints import warped
        from ..geometry.panels import split_bent_panels, tessellate
        from ..geometry.relax import relax_planes
        selected = [v for v in bm.verts if v.select]
        last = bm.select_history.active
        if len(selected) < 2:
            raise ValueError("Select at least two vertices")
        if self.destination == 'LAST' and last not in selected:
            raise ValueError("Select the destination vertex last, or use At Center")
        dest = last if last in selected else selected[0]
        point = (dest.co.copy() if self.destination == 'LAST' else
                 sum((v.co for v in selected), Vector()) / len(selected))
        indices = [v.index for v in selected if v != dest]
        target = dest.index

        def edit(mesh, split=False):
            v = mesh.verts[target]
            weld_selection(mesh, {mesh.verts[i]: v for i in indices})
            v.co = point
            mesh.normal_update()
            bent = [f for f in v.link_faces if warped(f)]
            if not bent:
                return
            if split:
                original = {w: w.co.copy() for f in bent for w in f.verts}
                split_bent_panels(mesh, tessellate(mesh, bent), {v}, original)
            else:
                relax_planes(mesh, [f.index for f in bent], True, pinned={v})

        try:
            commit(bm, edit)
        except ValueError:
            if not bpy.context.window_manager.ngon_adaptive:
                raise
            commit(bm, lambda m: edit(m, True))


class VertexRipMerge(MeshEdit, bpy.types.Operator):
    bl_idname = "mesh.vertex_rip_merge_keep_normals"
    bl_label = "Rip or Merge Corner"

    mode: bpy.props.EnumProperty(name="Operation", items=[
        ('RIP', "Rip", ""), ('MERGE', "Merge to Active Vertex", "")])
    distance: bpy.props.FloatProperty(name="Normal Offset", default=0.1, subtype='DISTANCE')
    corner_index: bpy.props.IntProperty(default=-1, options={'HIDDEN', 'SKIP_SAVE'})

    @property
    def static_preview(self):
        return self.mode == 'MERGE'

    def prepare_preview(self, bm):
        if sum(v.select for v in bm.verts) == 2:
            merge_pair(bm)
            self.mode = 'MERGE'
        else:
            i, j = corner(bm, self.corner_index)
            rip_edges(bm.faces[i], bm.verts[j])
            self.corner_index = j
            self.mode = 'RIP'

    def draw(self, context):
        if self.static_preview:
            self.layout.label(text="Merge to active vertex")
        else:
            self.layout.prop(self, 'distance')

    def apply_edit(self, bm):
        if self.mode == 'RIP':
            i, j = corner(bm, self.corner_index)
            commit(bm, lambda m: rip(m, i, j, self.distance))
        else:
            i, j = merge_pair(bm)

            def weld(mesh):
                source, dest = mesh.verts[i], mesh.verts[j]
                changed = [f for f in source.link_faces if dest not in f.verts
                           and abs((dest.co-source.co).dot(f.normal)) > PLANAR]
                if len(changed) > 1:
                    raise ValueError("Merge would change multiple face planes")
                weld_selection(mesh, {source: dest})

            commit(bm, weld)
