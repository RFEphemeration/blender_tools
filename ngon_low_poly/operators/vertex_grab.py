"""Grab a surface corner without requiring an active face."""
import bpy
from .edge_grab import EdgeGrab
from .interactive import PlaneDrag


class VertexGrab(EdgeGrab, PlaneDrag):
    vertex = True
    adaptive = False
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}
    factor: bpy.props.FloatProperty(name="Slide Factor", min=-100, soft_min=-1, max=1,
                                    options={'SKIP_SAVE'})
    distance: bpy.props.FloatProperty(name="Distance", subtype='DISTANCE', default=.1)
    weld: bpy.props.BoolProperty(name="Weld to Neighbor", options={'SKIP_SAVE'})


class VertexMove(VertexGrab, bpy.types.Operator):
    bl_idname = "mesh.ngon_move_vertex"
    bl_label = "Move Vertex"


class VertexMoveTopology(VertexGrab, bpy.types.Operator):
    bl_idname = "mesh.ngon_move_vertex_topology"
    bl_label = "Move Vertex with Topology Changes"
    adaptive = True
