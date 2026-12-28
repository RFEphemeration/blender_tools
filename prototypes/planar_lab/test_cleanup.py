"""Run with blender -b --factory-startup --python-exit-code 1 --python test_cleanup.py."""
import sys
from pathlib import Path
import json
import bpy
import bmesh

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from worker import clean, snapshot

fields = next(f for name,_,f in json.loads((here/'recipe.json').read_text(encoding='utf8'))
              if name == 'Clean geometry')
settings = {field[0]:field[2] for field in fields}


def check(points, faces, edges=(), **kwargs):
    mesh = bpy.data.meshes.new("Sample")
    mesh.from_pydata(points, edges, faces)
    obj = bpy.data.objects.new("Sample",mesh)
    before = snapshot([obj],2)
    warnings = []
    clean(obj,dict(settings, **kwargs),warnings)
    after = snapshot([obj],2)
    print(len(points),after['stats']['vertices'],after['stats']['faces'],warnings,after['issues']['flags'])
    assert not mesh.validate()
    return before,after


square = [(0,0,0),(1,0,0),(1,1,0),(0,1,0)]
quad = [(0,1,2,3)]
_,result = check(square+[(2,0,0),(2,1,0),(4,0,0)],quad,[(1,4),(1,5)])
assert len(result['points'])==4 and len(result['edges'])==4
before,result = check(square,[(0,2,1,3)])
assert 'invalid' in before['issues']['flags'].values() and not result['issues']['flags']
_,result = check(square,[(0,2,1,3)],repair=0)
assert 'invalid' in result['issues']['flags'].values()
before,result = check(square+[(.5,-.001,0)],quad+[(1,0,4)])
assert 'sliver' in before['issues']['flags'].values() and result['stats']['faces']==1
_,result = check(square+[(.00005,0,0)],[(0,4,1,2,3)],short=0,straight=0)
assert len(result['points'])==4
_,result = check(square+[(.5,0,0)],[(0,4,1,2,3)])
assert len(result['points'])==4
_,result = check(square+[(.5,0,0)],quad+[(1,0,4)])
assert result['stats']['faces']==1
_,result = check(square+[(.5,-1,-1),(.5,2,-1),(.5,.5,1)],quad+[(4,5,6)])
assert len(result['points'])==7 and 'contact' in result['issues']['flags'].values()
print("Cleanup tests passed")

from worker import routed_edit
bpy.ops.mesh.primitive_cube_add()
box = bpy.context.object
bpy.ops.mesh.primitive_torus_add(location=(4,0,0),major_segments=18,minor_segments=12)
ring = bpy.context.object
box.select_set(True)
bpy.context.view_layer.objects.active = box
bpy.ops.object.join()
counts = [0,0,0,0]
steps = [dict(stage='Randomize',enabled=True,noise=.2,seed=1,scope='boxy',tolerance=6,share=80),
         dict(stage='Triangulate',enabled=True,scope='boxy',tolerance=6,share=80),
         dict(stage='Subdivide',cuts=1,enabled=True,scope='other',tolerance=6,share=80)]
routed_edit(box,steps,[],counts)
assert counts == [1,1,1,2], counts
assert sum(len(p.vertices)==3 for p in box.data.polygons)==12
assert sum(len(p.vertices)==4 for p in box.data.polygons)==864
assert not box.data.validate()
print('Mixed island filters passed')

from mix import apply_mix, counts
from worker import index_mesh

def test_mix(points,faces,goal):
    bm = bmesh.new()
    verts = [bm.verts.new(p) for p in points]
    for loop in faces:
        bm.faces.new([verts[i] for i in loop])
    index_mesh(bm)
    warnings = []
    apply_mix(bm,dict(zip(('tris','quads','ngons'),goal)),warnings,'test')
    result = counts(bm)
    bm.free()
    assert not warnings, warnings
    return result

assert test_mix(square,quad,(100,0,0)) == [2,0,0]
assert test_mix(square,[(0,1,2),(0,2,3)],(0,100,0)) == [0,1,0]
assert test_mix(square+[(2,0,0),(2,1,0)],quad+[(1,4,5,2)],(0,0,100)) == [0,0,1]
assert test_mix(square+[(1,0,1),(1,1,1)],quad+[(1,4,5,2)],(0,0,100)) == [0,2,0]
# One of three quads split gives two triangles and two quads.
assert test_mix(square+[(2,0,0),(2,1,0),(3,0,0),(3,1,0)],
                quad+[(1,4,5,2),(4,6,7,5)],(50,50,0)) == [2,2,0]
print("Mix tests passed")

from touchup import features, touchup


def inspect_panel(points):
    bm = bmesh.new()
    bm.faces.new([bm.verts.new((x,y,0)) for x,y in points])
    index_mesh(bm)
    result = features(bm)
    bm.free()
    return result['concave']


assert inspect_panel([(0,0),(1,0),(2,0),(2,1),(1,1),(0,1)])==0
assert inspect_panel([(0,0),(1,.01),(2,0),(2,1),(1,1),(0,1)])==0
assert inspect_panel([(0,0),(1,.5),(2,0),(2,1),(1,1),(0,1)])==1
bm = bmesh.new()
v = [bm.verts.new(p) for p in square]
bm.faces.new([v[0],v[1],v[2]])
bm.faces.new([v[0],v[2],v[3]])
index_mesh(bm)
settings = dict(budget=1, travel=0, bend=40, concavity=100)
# Preserve seam edges.
bm.edges.get((v[0],v[2])).seam = True
assert not touchup(bm,settings)
bm.free()
print("Reference tests passed")

from touchup import quad_runs

def strip_mesh(n, closed=False):
    bm = bmesh.new()
    pairs = [(bm.verts.new((x,0,0)),bm.verts.new((x,1,0))) for x in range(n+1)]
    if closed:
        pairs.append(pairs[0])
    for (a,b),(c,d) in zip(pairs,pairs[1:]):
        bm.faces.new([a,c,d,b])
    index_mesh(bm)
    return bm

for size,closed,expected in [(1,False,[]),(2,False,[]),(6,False,[6]),(5,True,[6])]:
    bm = strip_mesh(size,closed)
    assert quad_runs(bm)==expected
    bm.free()
bm = strip_mesh(6)
touchup(bm,dict(settings,strips=250))
assert max(quad_runs(bm),default=0)<6
bm.free()
print("Quad strip tests passed")

from touchup import square_strength
bm = bmesh.new()
center = bm.verts.new((0,0,0))
ring = [bm.verts.new(p) for p in [(1,0,0),(0,1,0),(-1,0,0),(0,-1,0)]]
for i,v in enumerate(ring):
    bm.faces.new([center,ring[i-1],v])
index_mesh(bm)
assert features(bm)['square']==1 and not quad_runs(bm)
ring[0].co.y=1.5
bm.normal_update()
assert square_strength(center)==0 and features(bm)['square']==0
bm.free()
print("Square junction tests passed")

from touchup import quad_groups
for length in (2,6,7):
    bm = strip_mesh(length)
    profile = features(bm)
    assert profile['largestGroup']==length and profile['crowded']==0
    assert (profile['grouping']>0)==(length>6)
    bm.free()

def tile_mesh(tiles):
    bm = bmesh.new()
    verts = {}
    for x,y in tiles:
        loop = []
        for xy in ((x,y),(x+1,y),(x+1,y+1),(x,y+1)):
            if xy not in verts:
                verts[xy] = bm.verts.new((*xy,0))
            loop.append(verts[xy])
        bm.faces.new(loop)
    index_mesh(bm)
    return bm

bm = tile_mesh([(0,0),(1,0),(1,1),(2,2)])
assert sorted(len(g) for g in quad_groups(bm))==[1,3]
assert not quad_runs(bm)
bm.free()
bm = tile_mesh([(0,0),(1,0),(2,0),(1,1)])
assert features(bm)['crowded']==1 and features(bm)['grouping']>0
touchup(bm,dict(settings,groups=250))
assert features(bm)['crowded']==0
bm.free()
print("Quad group tests passed")
