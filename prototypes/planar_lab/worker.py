"""Run once per recipe inside a factory-startup Blender background process."""
import json
from collections import Counter
from math import radians, degrees
from pathlib import Path
import sys
import traceback

import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from planar_batch import Goals, index_mesh, plan, relax_planes, stats, warped, framing
from ngon_low_poly.geometry.transfer import replace_mesh


sys.path.insert(0, str(Path(__file__).resolve().parent))
from cleanup import clean, diagnose
from mix import apply_mix, counts
from touchup import features, touchup, square_strength, SQUARE_CUTOFF


def append_object(whole, obj):
    first = len(whole.verts)
    whole.from_mesh(obj.data)
    bmesh.ops.transform(whole, matrix=obj.matrix_world, verts=list(whole.verts)[first:])


def snapshot(objects, limit):
    whole = bmesh.new()
    for obj in objects:
        append_object(whole, obj)
    return describe(whole,limit)


def describe(whole, limit):
    index_mesh(whole)
    coords = [[round(x, 7) for x in v.co] for v in whole.verts]
    edges = [[v.index for v in e.verts] for e in whole.edges]
    issues = diagnose(whole, limit)
    issues['squares'] = [v.index for v in whole.verts if square_strength(v)>=SQUARE_CUTOFF]
    tris = whole.calc_loop_triangles()
    triangles = [[l.vert.index for l in t] for t in tris]
    issues['colors'] = [issues['flags'].get(t[0].face.index) for t in tris]
    metrics = stats(whole) if whole.faces else dict(vertices=len(whole.verts), faces=0, normals=0, warped=0)
    metrics['tris'], metrics['quads'], metrics['ngons'] = counts(whole)
    metrics['coverage'] = round(100*sum(f.calc_area() for f in whole.faces if len(f.verts)>4) /
                                max(1e-30,sum(f.calc_area() for f in whole.faces)))
    metrics['profile'] = features(whole)
    metrics['open'] = sum(not e.is_manifold for e in whole.edges)
    whole.free()
    return dict(points=coords, edges=edges, triangles=triangles, stats=metrics, issues=issues)


def edit(obj, recipe, warnings):
    ops = bpy.ops.mesh
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    if not obj.data.polygons:
        if any(s['enabled'] and s['stage']=='Clean geometry' for s in recipe):
            obj.data.clear_geometry()
        obj.select_set(False)
        return
    editing = False

    def run(op, **kwargs):
        if 'FINISHED' not in op(**kwargs):
            raise ValueError(f"{obj.name}: {op.idname()} failed")

    try:
        for config in recipe:
            if not config['enabled']:
                continue
            stage = config['stage']
            if stage not in ('Planar simplify','Clean geometry','Torus touchup'):
                if not editing:
                    bpy.ops.object.mode_set(mode='EDIT')
                    editing = True
                ops.select_all(action='SELECT')
            if stage == 'Triangulate':
                run(ops.quads_convert_to_tris, quad_method='BEAUTY', ngon_method='BEAUTY')
            elif stage == 'Subdivide':
                bm = bmesh.from_edit_mesh(obj.data)
                cuts = config['cuts']
                bound = len(bm.verts) + cuts*len(bm.edges) + cuts**2*len(bm.faces)
                if bound > 100000:
                    raise ValueError("Preview too large. Reduce cuts or remove subdivision.")
                run(ops.subdivide, number_cuts=cuts)
            elif stage == 'Randomize' and config['noise']:
                run(bpy.ops.transform.vertex_random, offset=config['noise'], seed=config['seed'])
            elif stage == 'Decimate' and config['ratio'] < 100:
                run(ops.decimate, ratio=config['ratio']/100)
            elif stage == 'Limited dissolve':
                run(ops.dissolve_limited, angle_limit=radians(config['angle']))
            elif stage == 'Make planar':
                run(ops.face_make_planar, repeat=config['iterations'])
            if stage in ('Make planar', 'Planar simplify', 'Clean geometry', 'Torus touchup'):
                if editing:
                    bpy.ops.object.mode_set(mode='OBJECT')
                    editing = False
                if stage == 'Clean geometry':
                    clean(obj, config, warnings)
                else:
                    fit(obj, config, warnings)
    finally:
        if editing:
            bpy.ops.object.mode_set(mode='OBJECT')
        obj.select_set(False)
    if not obj.data.polygons:
        raise ValueError(f"{obj.name}: all faces removed")
    for face in obj.data.polygons:
        face.use_smooth = False


def fit(obj, config, warnings):
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        index_mesh(bm)
        if not bm.faces:
            raise ValueError(f"{obj.name}: all faces removed")
        if config['stage'] == 'Make planar' and any(warped(f) for f in bm.faces):
            # A failed exact fit leaves the native preview available for inspection.
            trial = bm.copy()
            try:
                index_mesh(trial)
                relax_planes(trial, list(range(len(trial.faces))), False)
                from ngon_low_poly.geometry.topology import validate
                validate(trial, {})
                replace_mesh(bm, trial)
            except ValueError:
                warnings.append(f"{obj.name}: exact planar fit unavailable")
            finally:
                trial.free()
        if config['stage']=='Torus touchup':
            changes = touchup(bm, config)
            if '_report' in config:
                config['_report'].update(changes)
        if config.get('mix'):
            apply_mix(bm,config,warnings,obj.name)
        if config['stage'] == 'Planar simplify':
            initial = stats(bm)
            goals = Goals(max(4,round(len(bm.verts)*config['vertices']/100)),
                          max(1,round(initial['normals']*config['directions']/100)), radians(.1),
                          1, config['steps'], max(4,round(len(bm.faces)*config['faces']/100)))
            try:
                plan(bm, goals)
            except ValueError as exc:
                warnings.append(f"{obj.name}: Simplify skipped ({exc})")
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()


def island_routes(bm, recipe):
    """Classify once from input dihedrals, ignoring wire angles."""
    unseen = set(bm.verts)
    for seed in bm.verts:
        if seed not in unseen:
            continue
        unseen.remove(seed)
        verts = [seed]
        bends = []
        for v in verts:
            for e in v.link_edges:
                other = e.other_vert(v)
                if other in unseen:
                    unseen.remove(other)
                    verts.append(other)
                if e.is_manifold and v == e.verts[0]:
                    angle = degrees(e.calc_face_angle())
                    bends.append(min(angle, abs(angle-90)))
        cache = {}
        route = []
        for i, step in enumerate(recipe):
            if not step['enabled']:
                continue
            scope = step.get('scope','all')
            if scope != 'all':
                tol = step['tolerance']
                if tol not in cache:
                    cache[tol] = sum(x <= tol+1e-4 for x in bends)
                boxy = bool(bends) and 100*cache[tol] >= step['share']*len(bends)
                if boxy != (scope=='boxy'):
                    continue
            route.append(i)
        yield verts, tuple(route)


def routed_edit(obj, recipe, warnings, counts, baseline=None):
    def process(route):
        # Record each routed part just before the final touchup, even when
        # this part is excluded by the island filter.
        active = [s for s in route if s['enabled']]
        last = active.pop() if baseline is not None and active and active[-1].get('_capture') else None
        if active:
            edit(obj, active, warnings)
        if baseline is not None:
            append_object(baseline,obj)
        if last:
            edit(obj,[last],warnings)

    if not any(s['enabled'] and s.get('scope','all')!='all' for s in recipe):
        process(recipe)
        return
    source = bmesh.new()
    combined = bmesh.new()
    try:
        source.from_mesh(obj.data)
        index_mesh(source)
        groups = {}
        # Keep connected wires with their anchors when separating the mesh.
        routes = {}
        for verts, route in island_routes(source, recipe):
            if not any(v.link_faces for v in verts):
                continue
            for i in route:
                counts[i] += 1
            counts[-1] += 1
            for v in verts:
                routes[v] = route
        wire_route = tuple(i for i,s in enumerate(recipe) if s['enabled'] and
                           s['stage']=='Clean geometry' and s.get('scope','all')=='all')
        for v in source.verts:
            groups.setdefault(routes.get(v,wire_route),set()).add(v.index)
        if len(groups)<=1:
            process([recipe[i] for i in next(iter(groups),())])
            return
        for route, indices in groups.items():
            part = source.copy()
            mesh = obj.data.copy()
            try:
                bmesh.ops.delete(part,geom=[v for v in part.verts if v.index not in indices],context='VERTS')
                part.to_mesh(mesh)
                original = obj.data
                obj.data = mesh
                try:
                    process([recipe[i] for i in route])
                    combined.from_mesh(mesh)
                finally:
                    obj.data = original
            finally:
                part.free()
                bpy.data.meshes.remove(mesh)
        combined.to_mesh(obj.data)
        obj.data.update()
    finally:
        source.free()
        combined.free()


def convert(path, out, config):
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    if bpy.context.mode == 'EDIT_MESH':
        bpy.ops.object.mode_set(mode='OBJECT')
    objects = sorted((o for o in bpy.context.scene.objects if o.type=='MESH' and o.visible_get()),
                     key=lambda o:o.name)
    if not objects or bpy.context.mode != 'OBJECT':
        raise ValueError("Expected visible static mesh objects")
    for obj in objects:
        if (obj.library or obj.data.library or obj.data.shape_keys or obj.modifiers or
                obj.animation_data or any(x.hide for seq in (obj.data.vertices,obj.data.edges,
                                                            obj.data.polygons) for x in seq)):
            raise ValueError(f"{obj.name}: use a visible static mesh without modifiers or hidden elements")
    limit = next((s['width'] for s in reversed(config) if s['enabled'] and s['stage']=='Clean geometry'), 2)
    before = snapshot(objects, limit)
    if len(before['points']) > 100000:
        raise ValueError("Preview too large. Reduce cuts or disable subdivision.")
    warnings = []
    counts = [0]*(len(config)+1)
    report = Counter()
    config = [dict(s, _report=report) if s['stage']=='Torus touchup' else s for s in config]
    last = next((s for s in reversed(config) if s['enabled']),None)
    baseline = None
    if last and last['stage']=='Torus touchup':
        last['_capture'] = True
        report = last['_report'] = Counter()
        baseline = bmesh.new()
    bpy.ops.object.select_all(action='DESELECT')
    for obj in objects:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        routed_edit(obj, config, warnings, counts, baseline)
    prior = describe(baseline,limit) if baseline is not None else None
    after = snapshot(objects, limit)
    if after['stats']['open'] > before['stats']['open']:
        warnings.append('New boundary or non-manifold edges')
    if after['stats']['warped']:
        warnings.append(f"{after['stats']['warped']} non-planar faces")
    _,_,center,size,offset = framing(objects)
    for area in bpy.context.screen.areas:
        if area.type == 'VIEW_3D':
            space = area.spaces.active
            space.overlay.show_wireframes = True
            view = space.region_3d
            view.view_location = center
            view.view_distance = size*1.5
            view.view_rotation = (-offset).to_track_quat('-Z','Y')
            view.view_perspective = 'ORTHO'
    bpy.ops.wm.save_as_mainfile(filepath=str(out), copy=True, compress=True, relative_remap=True)
    return dict(before=before, after=after, warnings=warnings, counts=counts, prior=prior, touchup=report)


if __name__ == '__main__':
    root = Path(sys.argv[sys.argv.index('--')+1])
    job = json.loads((root/'job.json').read_text(encoding='utf8'))
    results = []
    for i,source in enumerate(job['sources']):
        path = Path(source)
        try:
            record = convert(path, root/f'{i}.blend', job['recipe'])
        except Exception as exc:
            traceback.print_exc()
            record = dict(error=str(exc))
        results.append(dict(name=path.stem, **record))
    (root/'result.json').write_text(json.dumps(dict(models=results,version=bpy.app.version_string),
                                               allow_nan=False),encoding='utf8')
