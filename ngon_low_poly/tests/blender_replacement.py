"""Exercise the shared replacement boundary in background Blender."""
import sys
from types import SimpleNamespace as NS
from mathutils import Vector
from pathlib import Path

import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ngon_low_poly.operators.island_preview import SlideSnap
from ngon_low_poly.geometry.replacement import supported_replacement
from ngon_low_poly.geometry.topology import index_mesh
from ngon_low_poly.operators.face_rotate_topology import RotationSession
from ngon_low_poly.operators.edge_transform import EdgeSession


def snapshot(bm):
    return ([(v, tuple(v.co), v.hide, v.select) for v in bm.verts],
            [(e, e.hide, e.select) for e in bm.edges],
            [(f, f.hide, f.select) for f in bm.faces],
            bm.faces.active, list(bm.select_history))


def reject(bm, session, candidate, reason):
    before = snapshot(bm)
    try:
        session.stage(candidate)
    except ValueError as exc:
        assert reason in str(exc), exc
    else:
        raise AssertionError("Unexpectedly accepted invalid replacement")
    assert snapshot(bm) == before


bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2)
index_mesh(bm)
top = max(bm.faces, key=lambda f: f.normal.z)
bottom = min(bm.faces, key=lambda f: f.normal.z)
bottom.hide = True
top.select_set(True)
bm.faces.active = top
bm.select_history.add(top)
original = snapshot(bm)
session = RotationSession(bm, top)
session.show(session.translate(.12))
assert not list(bm.select_history)
bm.select_history.add(bm.faces.active)
target = session.supports[0].translated(.2)
points, loops = session.solid.cut(target)
# Reverse the last panel to force rollback after partial allocation.
last = next(reversed(loops))
bad = {**loops, last: loops[last][::-1]}
reject(bm, session, supported_replacement(points, bad, session.supports, {0: target},
                                          reconcile=False), "Reversed face")
session.restore()
assert snapshot(bm) == original

# Local edits and clipped planes use the same staging checks.
vertex = top.verts[0]
candidate = session.patch.propose({vertex: vertex.co + top.normal * .1})
assert snapshot(bm) == original
session.show(session.stage(candidate))
session.restore()
assert snapshot(bm) == original

edge = EdgeSession(bm, top.edges[0])
candidate = edge.patch.propose({})
candidate.loops[0] = [0, 1, 2, 3]
candidate.loops[edge.second_index] = [0, 4, 2, 5]
reject(bm, edge, candidate, "selected edge disappeared")

# Fragments of the second moving face inherit its changed plane.
other = edge.second_index
target = edge.supports[other].translated(.1)
fragment = (other, 1)
split = supported_replacement([], {other: [], fragment: []}, edge.supports,
                              {other: target}, reconcile=False)
assert split.supports[fragment] == split.supports[other] == target
bm.free()
print("Replacement staging, fragment supports and rollback passed")


# An inset dent with a triangulated underside forces the general solver.
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2)
bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=15, use_grid_fill=True)
index_mesh(bm)
panel = min(bm.faces, key=lambda f: (f.calc_center_median() - Vector((0, 0, 1))).length)
bmesh.ops.inset_individual(bm, faces=[panel], thickness=.02, depth=-.025)
bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if f.normal.z < -.5])
index_mesh(bm)
# Distinct IDs expose data dropped or blended on unchanged elements.
panel_index = panel.index
vid = bm.verts.layers.int.new("corner_id")
eid = bm.edges.layers.int.new("edge_id")
fid = bm.faces.layers.int.new("panel_id")
uv = bm.loops.layers.uv.new("UVMap")
for seq, layer in ((bm.verts, vid), (bm.edges, eid), (bm.faces, fid)):
    for i, elem in enumerate(seq):
        elem[layer] = i + 1
for face in bm.faces:
    for i, loop in enumerate(face.loops):
        loop[uv].uv = (i * .25, face[fid] * .125)
    face.material_index = face[fid] % 3
for edge in bm.edges:
    edge.seam = bool(edge[eid] % 2)


def attributes(faces):
    return {f[fid]: (f.material_index, tuple(
        (l.vert[vid], l.edge[eid], l.edge.seam, tuple(l[uv].uv)) for l in f.loops))
        for f in faces}


index_mesh(bm)
panel = bm.faces[panel_index]
source_data = attributes(bm.faces)
panel.select_set(True)
bm.faces.active = panel
bm.select_history.add(panel)
original = snapshot(bm)
session = RotationSession(bm, panel)
assert not session.convex
layout = session.layout
# Off-panel points require no search until their position actually changes.
session.check_travel(layout.points, .001)
assert 'original' not in vars(session)
remote = max(range(len(layout.points)), key=lambda i: -layout.points[i][2])
moved_points = layout.points.copy()
moved_points[remote] = (20, 20, 20)
for points, cap in ((layout.points, {remote}), (moved_points, set())):
    try:
        session.check_travel(points, .001, cap)
    except ValueError as exc:
        assert "travel limit" in str(exc)
    else:
        raise AssertionError("Corner exceeded travel")
displayed = None
for angle in (.01, -.02, .015, .01):
    target = session.planes[panel].rotated((1, .4, 0), panel.calc_center_median(), angle)
    points, loops = layout.rebuild(session.planes, target)
    result = session.generate(target)
    session.show(result)
    assert session.layout is layout
    assert result[0] is session.preview and result is session.coordinate_result
    if displayed is not None:
        assert result[0] is displayed
    displayed = result[0]
    assert attributes(result[1].values()) == source_data
    before_failure = snapshot(bm)
    bad = points.copy()
    bad[loops[0][0]] = bad[loops[0][1]]
    try:
        session.build_layout(bad, loops, target)
    except ValueError:
        pass
    else:
        raise AssertionError("Accepted collapsed preview edge")
    assert snapshot(bm) == before_failure
    assert all(e.is_manifold for v in result[0] for e in v.link_edges)
    assert set(result[1]) == set(loops)
    for i, ring in loops.items():
        assert [tuple(v.co) for v in result[1][i].verts] == [tuple(Vector(points[j])) for j in ring]
    loops[0].clear()
    assert layout.rings[0]
session.restore()
assert snapshot(bm) == original
# Alternate solver paths without changing the source of later candidates.
moved = panel.verts[0]
for dz in (.001, -.001, .001):
    candidate = session.patch.propose({moved: moved.co + Vector((0, 0, dz))})
    assert session.patch.layout is layout
    assert candidate.points[layout.ids[moved]] != moved.co
    assert layout.points[layout.ids[moved]] == tuple(moved.co)
    assert all(candidate.loops[i] == ring for i, ring in layout.rings.items()
               if moved not in session.faces[i].verts)
    session.show(session.stage(candidate))
    session.show(session.generate(target))
    assert all(not v.hide for v in session.preview)
    assert not bm.faces.active.hide and bm.faces.active.select
session.restore()
assert snapshot(bm) == original
assert attributes(bm.faces) == source_data
session.show(session.generate(target))
session.finish()
assert attributes(bm.faces) == source_data
assert bm.faces.active == bm.select_history.active
bm.free()
print("Concave mixed-panel replay and cancel passed")


# Two faces share a subdivided seam. Adjacent panels alone cannot
# distinguish its two segments or identify open boundary edges.
bm = bmesh.new()
layer = bm.edges.layers.int.new("segment")
v = [bm.verts.new((x, y, 0)) for y in (0, 1) for x in (0, 1, 2)]
mid = bm.verts.new((1, .5, 0))
left = bm.faces.new([v[0], v[1], mid, v[4], v[3]])
bm.faces.new([v[1], v[2], v[5], v[4], mid])
index_mesh(bm)
for edge in bm.edges:
    edge[layer] = edge.index + 1
    edge.seam = edge.index % 2 == 0
    edge.smooth = not edge.seam


def segment_tags(edges):
    return {tuple(sorted(tuple(v.co) for v in e.verts)): (e[layer], e.seam, e.smooth)
            for e in edges}


original = segment_tags(bm.edges)
session = RotationSession(bm, left)
for accept in (False, True):
    result = session.flex_patch({v[0]: v[0].co + Vector((0, 0, .1))})
    session.show(result)
    after = segment_tags({e for vert in result[0] for e in vert.link_edges})
    retained = original.keys() & after.keys()
    assert len(retained) == 6
    assert all(original[key] == after[key] for key in retained)
    if accept:
        session.finish()
        assert segment_tags(bm.edges) == after
    else:
        session.restore()
        assert segment_tags(bm.edges) == original
bm.free()
print("Open boundaries and segmented seams passed")


class SnapTest(SlideSnap):
    session = NS(active_index=0)
    amount_property = 'distance'
    units_per_pixel = .01
    snap_requested = True

    def try_amount(self, value):
        self.trials.append(value)
        self.distance = value
        self.result = ([], {0: NS(verts=[NS(co=Vector((1, 0, value)))])})
        return True


for sign in (-1, 1):
    tool = SnapTest()
    tool.distance = sign * .3
    tool.trials = []
    tool.contacts = [(sign * .3, Vector((2, i, .3))) for i in range(50)]
    tool.contacts.extend((sign * .35, Vector((i, 0, sign * .35))) for i in range(20, 0, -1))
    tool.resolve_amount()
    assert tool.snapped and tool.distance == sign * .35
    assert tool.trials == [sign * .3, sign * .35]
print("Dense slide contacts passed")
