"""Run through Blender with --factory-startup --disable-autoexec --background."""
import argparse
import hashlib
import json
from math import degrees, radians, tan, atan2
from pathlib import Path
from random import Random
import sys

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here.parent), str(here)]
from ngon_low_poly.geometry.constraints import warped
from ngon_low_poly.geometry.relax import relax_planes
from ngon_low_poly.geometry.topology import index_mesh, validate
from ngon_low_poly.simplification.normal_clustering import direction_count
from ngon_low_poly.simplification.objective import Goals
from ngon_low_poly.simplification.optimizer import plan


def quality(bm):
    """Distribution of each triangle's smallest interior angle."""
    angles = []
    for tri in bm.calc_loop_triangles():
        p = [l.vert.co for l in tri]
        sides = [(p[i-1]-a,p[i-2]-a) for i,a in enumerate(p)]
        angles.append(min(degrees(atan2(u.cross(v).length, u.dot(v))) for u,v in sides))
    angles.sort()
    return dict(min_deg=round(angles[0],6), p10_deg=round(angles[len(angles)//10],3),
                below_15=sum(a<15 for a in angles), triangles=len(angles))


def stats(bm):
    index_mesh(bm)
    return dict(vertices=len(bm.verts), faces=len(bm.faces),
                normals=direction_count(bm.faces, radians(.1)),
                warped=sum(warped(f) for f in bm.faces), **quality(bm))


def topology(bm):
    index_mesh(bm)
    validate(bm,{})
    if any(not e.is_manifold for e in bm.edges) or any(not v.is_manifold for v in bm.verts):
        raise ValueError("Expected a closed manifold")
    todo = set(bm.verts)
    components = []
    while todo:
        stack = [todo.pop()]
        verts = set()
        while stack:
            v = stack.pop()
            verts.add(v)
            for edge in v.link_edges:
                other = edge.other_vert(v)
                if other in todo:
                    todo.remove(other)
                    stack.append(other)
        components.append(len(verts)-len({e for v in verts for e in v.link_edges})
                          +len({f for v in verts for f in v.link_faces}))
    tree = BVHTree.FromBMesh(bm)
    for i,j in tree.overlap(tree):
        if i<j and set(bm.faces[i].verts).isdisjoint(bm.faces[j].verts):
            raise ValueError(f"Surface intersection between faces {i} and {j}")
    return sorted(components)


def feature(e, angle):
    return (not e.is_manifold or e.seam or not e.smooth or e.calc_face_angle()>angle
            or e.link_faces[0].material_index != e.link_faces[1].material_index)


def triangulate(bm):
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts)>3], quad_method='BEAUTY')
    index_mesh(bm)


def regularize(bm, opt):
    """Recover flat quad pairs to split across the long direction only."""
    for _ in range(opt.passes):
        diagonals = [e for e in bm.edges if not feature(e, radians(.1))
                     and all(max(g.edges,key=lambda h:h.calc_length()) == e for g in e.link_faces)]
        bmesh.ops.dissolve_edges(bm, edges=diagonals, use_verts=False)
        edges = set()
        for f in bm.faces:
            if len(f.verts) == 4:
                a,b,c,d = (e.calc_length() for e in f.edges)
                if min(a+c,b+d) < tan(radians(opt.angle))*max(a+c,b+d):
                    edges.update(list(f.edges)[int(a+c < b+d)::2])
            elif min(l.calc_angle() for l in f.loops) < radians(opt.angle):
                edges.add(max(f.edges, key=lambda e:e.calc_length()))
        if edges:
            bmesh.ops.subdivide_edges(bm, edges=sorted(edges,key=lambda e:e.index),
                                      cuts=1, use_grid_fill=True)
        triangulate(bm)
        eligible = [e for e in bm.edges if not feature(e, radians(.1))]
        if eligible:
            bmesh.ops.beautify_fill(bm, faces=list(bm.faces), edges=eligible, method='AREA')
            index_mesh(bm)
        if not edges:
            break


def randomize(bm, opt, rng):
    hard = {v for e in bm.edges if feature(e,radians(opt.crease)) for v in e.verts}
    for v in bm.verts:
        if v in hard or rng.random() > opt.density:
            continue
        scale = min(e.calc_length() for e in v.link_edges)
        v.co += v.normal * (rng.uniform(-1,1)*opt.noise*scale)
    index_mesh(bm)


def convert(obj, opt):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    rows = {}
    try:
        rows['source'] = stats(bm)
        triangulate(bm)
        original = topology(bm)
        rows['triangulate'] = stats(bm)
        volume = bm.calc_volume(signed=True)
        if volume <= 0:
            raise ValueError('Expected positive oriented volume')
        rng = Random(f"{opt.seed}:{obj.name}")

        def stage(name, edit):
            nonlocal bm
            trial = bm.copy()
            try:
                index_mesh(trial)
                edit(trial)
                if topology(trial) != original:
                    raise ValueError('Component count or genus changed')
                if abs(trial.calc_volume(signed=True)/volume-1) > opt.volume:
                    raise ValueError('Volume drift exceeds budget')
                metrics = stats(trial)
                # Reject near-zero tessellation slivers even if the n-gon
                # itself is planar and has substantial area.
                if metrics['min_deg'] < min(.01, rows['triangulate']['min_deg']):
                    raise ValueError('Nearly degenerate tessellation')
                if name == 'regularize':
                    before = rows['triangulate']
                    if (metrics['p10_deg'] < before['p10_deg'] or
                            metrics['below_15']/metrics['triangles'] > before['below_15']/before['triangles'] + .005 or
                            metrics['min_deg'] < .98*before['min_deg'] or
                            (metrics['p10_deg'] == before['p10_deg'] and
                             metrics['below_15'] >= before['below_15'] and
                             metrics['triangles'] > before['triangles'])):
                        raise ValueError('Lower-tail triangle quality regressed')
                bm.free()
                bm,trial = trial,None
                rows[name] = metrics
            except (ValueError, RuntimeError) as exc:
                rows[name] = dict(**stats(bm), skipped=str(exc))
            finally:
                if trial is not None:
                    trial.free()

        stage('regularize', lambda m: regularize(m,opt))
        stage('randomize', lambda m: randomize(m,opt,rng))
        def dissolve(m, angle):
            bmesh.ops.dissolve_limit(m, angle_limit=radians(angle),
                edges=list(m.edges), verts=list(m.verts), delimit={'MATERIAL','SEAM','SHARP','UV'})
            clean(m)
            index_mesh(m)
            rows['dissolve'] = stats(m)
            if rows['dissolve']['warped']:
                relax_planes(m, [f.index for f in m.faces if len(f.verts)>3], False)
            clean(m)

        def clean(m):
            straight = [v for v in m.verts if len(v.link_edges)==2 and len(v.link_faces)==2
                        and all(len(f.verts)>3 for f in v.link_faces)
                        and not m.loops.layers.uv and not any(e.seam for e in v.link_edges)
                        and v.calc_edge_angle() < .0008]
            if straight:
                bmesh.ops.dissolve_verts(m, verts=straight, use_face_split=False)

        for factor in (1, .7, .4):
            angle = opt.dissolve * factor
            stage('planarize', lambda m: dissolve(m, angle))
            rows['dissolve_angle'] = angle
            if 'skipped' not in rows['planarize']:
                break
            rows.setdefault('retries', []).append([angle,rows['planarize']['skipped']])

        def simplify(m):
            initial = rows['planarize']
            for e in m.edges:
                if feature(e,radians(opt.crease)):
                    e.smooth = False
            goals = Goals(max(4,round(initial['vertices']*opt.vertices)),
                          max(1,round(initial['normals']*opt.normals)), radians(.1),
                          opt.shape, opt.steps, max(4,round(initial['faces']*opt.faces)),
                          radians(opt.merge), opt.batch)
            plan(m, goals)
            clean(m)
            if len(m.faces) > initial['faces']:
                raise ValueError("Simplify added faces")

        stage('simplify', simplify)
        rows['euler'] = original
        rows['volume_change'] = round(bm.calc_volume(signed=True)/volume-1,5)
        for f in bm.faces:
            f.smooth = False
        bm.to_mesh(obj.data)
        obj.data.update()
        return rows
    finally:
        bm.free()


def digest(data):
    h = hashlib.sha256()
    for v in data.vertices:
        h.update(repr(tuple(v.co)).encode())
    for p in data.polygons:
        h.update(repr((tuple(p.vertices),p.material_index)).encode())
    return h.hexdigest()


def framing(objects):
    points = [obj.matrix_world @ v.co for obj in objects for v in obj.data.vertices]
    lo,hi = (Vector(tuple(map(fn,zip(*points)))) for fn in (min,max))
    center = (lo+hi)*.5
    size = max(hi-lo)
    offset = Vector((.37,-1,.22 if hi.z-lo.z > .55*size else .92))
    return points,lo,center,size,offset


def preview(objects, path):
    scene = bpy.data.scenes.new("Planar preview")
    for obj in objects:
        scene.collection.objects.link(obj)
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 12
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 720
    scene.render.resolution_y = 600
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = str(path)
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (.28,.33,.44)
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    points,lo,center,size,offset = framing(objects)
    def place(data, xyz, aim):
        obj = bpy.data.objects.new(data.name,data)
        scene.collection.objects.link(obj)
        obj.location = xyz
        obj.rotation_euler = (aim-xyz).to_track_quat('-Z','Y').to_euler()
        return obj

    camera = bpy.data.cameras.new("Preview")
    scene.camera = place(camera,center+offset*size*2,center)
    camera.type = 'ORTHO'
    camera.clip_end = size*100
    camera.clip_start = .001*size
    axes = scene.camera.rotation_euler.to_matrix().transposed()
    projected = [axes@(p-center) for p in points]
    widths = [(max(axis)-min(axis), (max(axis)+min(axis))*.5) for axis in zip(*projected)]
    camera.ortho_scale = max(widths[0][0], widths[1][0]*1.2)*1.18
    scene.camera.location += axes.transposed() @ Vector((widths[0][1],widths[1][1],0))
    for loc,power,scale in [((-1,-1,1.8),52,.9),((1,.7,1.4),32,.65)]:
        light = bpy.data.lights.new("Softbox",'AREA')
        light.energy = power*size**2
        light.shape = 'DISK'
        light.size = scale*size
        place(light,center+size*Vector(loc),center)
    floor = bpy.data.meshes.new("Ground")
    floor.from_pydata([(center.x+i*size*50,center.y+j*size*50,lo.z-.002*size)
                       for i,j in ((-1,-1),(1,-1),(1,1),(-1,1))],[],[(0,1,2,3)])
    scene.collection.objects.link(bpy.data.objects.new("Ground",floor))
    mat = bpy.data.materials.new("Paper")
    mat.diffuse_color = (.64,.67,.72,1)
    floor.materials.append(mat)
    bpy.ops.render.render(write_still=True, scene=scene.name)


def model_stats(objects):
    # Count shared directions across objects in world space.
    whole = bmesh.new()
    try:
        for obj in objects:
            first = len(whole.verts)
            whole.from_mesh(obj.data)
            for v in list(whole.verts)[first:]:
                v.co = obj.matrix_world @ v.co
        return stats(whole)
    finally:
        whole.free()


def process(source, dest, opt):
    output = dest/source.name
    png = output.with_suffix('.png')
    report = output.with_suffix('.json')
    if any(p.exists() for p in (output,png,report)):
        raise FileExistsError(f"Use a fresh output directory for {source.name}")
    def load(path):
        bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=False,use_scripts=False)
        return sorted((o for o in bpy.context.scene.objects if o.type=='MESH'), key=lambda o:o.name)
    objects = load(source)
    if not objects:
        raise ValueError('No meshes')
    if any(o.instance_type != 'NONE' for o in bpy.context.scene.objects):
        raise ValueError('Realize instances in a separate source copy first')
    records = {}
    before = model_stats(objects)
    for obj in objects:
        if (not obj.visible_get() or obj.mode != 'OBJECT' or obj.hide_render or obj.modifiers or obj.data.shape_keys or obj.library or obj.data.library
                or obj.animation_data or obj.parent or obj.hide_get() or obj.hide_viewport
                or any(e.hide for seq in (obj.data.vertices,obj.data.edges,obj.data.polygons) for e in seq)):
            raise ValueError(f"{obj.name}: expected a visible static local mesh")
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        records[obj.name] = convert(obj,opt)
        records[obj.name]['digest'] = digest(obj.data)
    _,_,center,size,offset = framing(objects)
    for area in bpy.context.screen.areas:
        if area.type == 'VIEW_3D':
            space = area.spaces.active
            space.shading.color_type = 'MATERIAL'
            space.overlay.show_overlays = False
            view = space.region_3d
            view.view_location = center
            view.view_distance = size*1.6
            view.view_rotation = (-offset).to_track_quat('-Z','Y')
            view.view_perspective = 'ORTHO'
    bpy.ops.wm.save_as_mainfile(filepath=str(output), copy=True, compress=True)
    objects = load(output)
    assert set(records)=={o.name for o in objects}
    for obj in objects:
        record = records[obj.name]
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            assert digest(obj.data)==record['digest'] and topology(bm)==record['euler']
        finally:
            bm.free()
    if opt.examples:
        import planar_examples
        planar_examples.verify(source.stem,objects)
        if source.stem == 'torus':
            ring = records['Torus']
            assert ring['euler'] == [0]
            if opt.angle == 26 and opt.passes:
                assert ring['regularize']['p10_deg'] > ring['triangulate']['p10_deg']
        else:
            assert all(row['euler']==[2] for row in records.values())
    after = model_stats(objects)
    report.write_text(json.dumps(dict(source=source.name, blender=bpy.app.version_string,
                                      settings=vars(opt), objects=records,
                                      before=before, after=after),
                                 indent=2, default=str),encoding='utf8')
    preview(objects,png)
    print('Verified',output,flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input',type=Path)
    parser.add_argument('--output',type=Path, required=True)
    parser.add_argument('--examples',action='store_true')
    for key,value in dict(seed=55, passes=2, angle=26., noise=.08, density=.35, crease=38., dissolve=5.,
                          vertices=.86, faces=.62, normals=.53, shape=3., steps=200, batch=8,
                          merge=15., volume=.075).items():
        parser.add_argument('--'+key,type=type(value),default=value)
    opt = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or '--disable-autoexec' not in sys.argv[:sys.argv.index('--')]:
        parser.error('Run in background with --disable-autoexec')
    if bool(opt.input) == opt.examples:
        parser.error('Choose --input or --examples')
    if (not 0 <= opt.passes <= 4 or not 0 <= opt.angle <= 45 or
            not 0 <= opt.noise <= .5 or opt.steps < 0 or opt.batch < 1 or opt.shape < 0 or
            not all(0 <= x <= 1 for x in (opt.vertices,opt.faces,opt.normals,opt.density,opt.volume)) or
            not all(0 <= x <= 90 for x in (opt.crease,opt.merge,opt.dissolve))):
        parser.error('Invalid conversion settings')
    dest = opt.output.resolve()
    dest.mkdir(parents=True,exist_ok=True)
    if opt.examples:
        import planar_examples
        root = dest/'sources'
        root.mkdir(exist_ok=False)
        for name in ('torus','torii'):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            getattr(planar_examples,name)()
            bpy.context.view_layer.update()
            bpy.ops.wm.save_as_mainfile(filepath=str(root/(name+'.blend')), compress=True)
    else:
        if not opt.input or not opt.input.is_dir() or opt.input.resolve()==dest:
            parser.error('Specify a source folder and a separate destination')
        root = opt.input.resolve()
    files = sorted(root.glob('*.blend'))
    if not files:
        parser.error('No .blend files found')
    failures = []
    for source in files:
        try:
            process(source,dest,opt)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            failures.append((source.name,str(exc)))
    if failures:
        raise RuntimeError(failures)


if __name__ == '__main__':
    main()
