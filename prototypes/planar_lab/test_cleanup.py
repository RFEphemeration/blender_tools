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
