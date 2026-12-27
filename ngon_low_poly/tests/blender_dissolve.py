from pathlib import Path
import sys
import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import ngon_low_poly as addon
from ngon_low_poly.geometry.topology import index_mesh, validate

addon.register()
ops = bpy.ops.mesh
for kind in ('VERT', 'EDGE'):
    for mode in ('AVERAGE', 'ACTIVE'):
        data = bpy.data.meshes.new("Fold")
        coords = [(-1,-1,0),(1,-1,0),(1,1,.1),(-2,1,0)]
        faces = [(0,1,2),(2,3,0)]
        if kind == 'VERT':
            coords.append((0,0,.25))
            faces = [(i,(i+1)%4,4) for i in range(4)]
        data.from_pydata(coords, [], faces)
        obj = bpy.data.objects.new("Fold",data)
        bpy.context.collection.objects.link(obj)
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode='EDIT')
        ops.select_mode(type=kind)
        ops.select_all(action='DESELECT')
        bm = bmesh.from_edit_mesh(data)
        index_mesh(bm)
        bm.faces.active = bm.faces[0]
        normal = bm.faces.active.normal.copy()
        if mode == 'AVERAGE':
            # Interior edges cancel in the area vector of the entire fan.
            a, b, c, d = (v.co for v in bm.verts[:4])
            normal = (c-a).cross(d-b).normalized()
        if kind == 'EDGE':
            bm.edges.get([bm.verts[0],bm.verts[2]]).select_set(True)
            result = ops.ngon_dissolve_edge(mode=mode)
        else:
            bm.verts[4].select_set(True)
            result = ops.ngon_dissolve_vertex(mode=mode)
        assert result == {'FINISHED'}
        index_mesh(bm)
        validate(bm,{})
        assert len(bm.faces) == 1 and len(bm.verts) == 4 and bm.faces.active.select
        assert (normal - bm.faces.active.normal).length < 1e-5
        bpy.ops.object.mode_set(mode='OBJECT')
addon.unregister()
print('Dissolve tests passed')
