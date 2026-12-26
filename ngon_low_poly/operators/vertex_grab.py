"""Grab a surface corner without requiring an active face."""
import bpy
import bmesh
from .edge_grab import EdgeGrab
from .interactive import PlaneDrag


class VertexGrab(EdgeGrab, PlaneDrag):
    vertex = True
    adaptive = False
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}
    distance: bpy.props.FloatProperty(name="Distance", subtype='DISTANCE', default=.1)
    weld: bpy.props.BoolProperty(name="Weld to Neighbor", options={'SKIP_SAVE'})

    def refresh(self, context):
        self.bm.normal_update()
        bmesh.update_edit_mesh(self.mesh, loop_triangles=True, destructive=self.adaptive)
        context.area.tag_redraw()


class VertexMove(VertexGrab, bpy.types.Operator):
    bl_idname = "mesh.ngon_move_vertex"
    bl_label = "Move Vertex"


class VertexMoveTopology(VertexGrab, bpy.types.Operator):
    bl_idname = "mesh.ngon_move_vertex_topology"
    bl_label = "Move Vertex with Topology Changes"
    adaptive = True
