# blender_tools

Experimental Blender tools for modeling and simplifying low-poly meshes with
planar n-gons.

The artistic goal is to preserve both detailed silhouettes and intricate
lines within the model while reducing shading variation. When many surfaces
share an orientation, they respond similarly to light from the same direction.
Under complex lighting, this may give the model a more limited color palette, though shadows,
materials and local lighting can still produce variation.

The tools aim to achieve this effect by changing the geometry itself.
Throughout this project, a face normal means the direction determined by
the face's geometry.

## Install and try it

This experimental add-on has been tested in Blender 5.3.1. Run
`python build.py` from the repository root, then choose **Install from Disk**
in Blender's Add-ons preferences and select `dist/ngon_low_poly.zip`.
Enable **N-Gon Planar Modeling**. Edit a single mesh and open **N-Gon**
in the 3D View sidebar or **Mesh > Planar Modeling**.

Try the tools on a duplicate first. On a default cube, select only the top
face and run **Translate Face Along Normal** with a distance of 0.5.
Then try **Rotate Face Plane** around the local X axis. The sides should
stay vertical. The operators use numeric dialogs and support Undo.
Distances, axes and pivot coordinates are in object space.

| Tool | Selection and settings |
| --- | --- |
| Translate Face Along Normal | Select one face. Positive distance follows the face normal. |
| Rotate Face Plane | Select one face. Set an axis and angle. Use the face center or supply a pivot. |
| Merge Faces Onto Plane | Select two faces sharing one edge. Choose the active face plane or an average normal through the shared edge. |
| Slide Corner Along Neighbor Planes | Select the face to change, switch to vertex mode and select just one corner. Moving it triangulates the active polygon if needed. |
| Rip or Merge Corner | For Rip, use the same selection at a closed corner with four or more edges. For Merge, select two adjacent vertices, destination last. The weld permits one incident plane to change. |
| Simplify Vertices and Normals | Operates on the entire mesh regardless of selection. Set both targets, angular tolerance, shape weight and edit limit. Start with a few steps. |

The original unfinished scripts are preserved in [prototypes](prototypes/)
for reference and excluded from the add-on.

## Editing a face

The artist chooses a face to change. Its neighbors should stay on their
existing planes, even as their outlines change. At a corner shared by three
faces, the two neighboring planes typically intersect along a line. The
vertex slides along that line to meet the edited face's new plane.

| Operation | Intended behavior |
| --- | --- |
| Translate face | Offset the face along its normal. Slide all its vertices together along their respective incident edge lines. |
| Rotate face | Rotate the face plane about a pivot and axis. Slide each corner along its edge line until it meets the rotated plane. |
| Merge faces | Bring two adjacent faces onto a common plane and dissolve their shared boundary. Use the active face's normal or the average of both normals. |

For example, moving the top of a tapered box upward should extend the sloping
side edges and change the size of the top face. The side faces keep their
original slopes.

Some edits leave no single point where all required planes meet. The
face operators reject incompatible constraints. Rip is a separate tool
for splitting a high-valence corner into a stationary and a moving vertex.
Automatic topology repair during face edits remains future work.

## Simplifying a mesh

The simplifier has two targets for the whole mesh.

- **Vertex count** controls geometric complexity.
- **Distinct face normal count** controls the number of surface orientations.
  Two disconnected faces pointing in the same direction count once, even
  if they lie on different planes. Opposite directions count separately.

The simplifier evaluates both targets together. An edge collapse may
remove a vertex but introduce several new orientations. Aligning two face
normals may make a shared edge redundant and allow vertices to be dissolved.
Each candidate edit should account for both effects and the resulting change
in shape.

Interior lines form where surfaces with different normals meet. Even with a
single material across the entire mesh, light can reveal these edges as
sharp changes in shading. For example, a panel with many parallel pleats
can have dozens of ridges and valleys using just two alternating surface
orientations. Coplanar triangles can subdivide each slope without adding
new normal directions or visible shading breaks.

### How the search works

Each step tries edge collapses, adjacent face merges and alignment of
groups of similarly oriented faces to another existing direction. The
score adds the fractional excess above each target and a weighted penalty
for vertex displacement. The best strictly improving edit wins. The search
stops on reaching both targets, exhausting the step budget or finding no
improvement. Results are reported in Blender's status message.

Direction counting groups faces within the angular tolerance of a
representative, starting with the largest faces. Changing tolerance can
change the count without changing the geometry. Shape weight penalizes
movement at each step. It does not directly measure silhouette or shading
error. Preserving interior linework while meeting both targets remains
an artistic and technical question.

### Limits

- Use small meshes. The search runs synchronously and tests candidates on
  full mesh copies. Larger meshes can stall the interface.
- Use planar, consistently wound surfaces without loose elements, hidden
  vertices or shape keys. Open boundaries are allowed. Planarity tolerance
  is 0.00001 local units. Very small or very large meshes may need rescaling.
- Validation catches degenerate edges, many face inversions and crossed
  polygon boundaries. It does not check collisions between different faces.
  Inspect the result, including UVs, material boundaries and sharp details.
- The greedy search can stop short of either target. It cannot guarantee
  preservation of every crease or the silhouette.

## Development

For live development on Windows, link the source folder once from the
repository root in PowerShell. Skip the ZIP installation on this machine.
The destination must be unused.

```powershell
$addons = "$env:APPDATA\Blender Foundation\Blender\5.3\scripts\addons"
New-Item -ItemType Directory -Force -Path $addons | Out-Null
New-Item -ItemType Junction -Path "$addons\ngon_low_poly" -Target (Resolve-Path .\ngon_low_poly).Path
```

Enable **N-Gon Planar Modeling** in Preferences > Add-ons once. Restart
Blender if the new entry is missing. After saving Python changes, use
**F3 > Reload Scripts**. This reloads all Blender scripts. Disabling and
re-enabling just this add-on also refreshes its submodules.
Avoid installing a ZIP over the junction because it points into the checkout.

To verify the link and two consecutive reloads without saving preferences,
run `blender -b --factory-startup --python-exit-code 1 --python ngon_low_poly/tests/blender_reload.py`.

`geometry/` contains the plane math, constraint solver and BMesh checks.
`operators/` connects edits to Blender. `simplification/` contains direction
grouping, candidate generation, scoring and search. `ui/` registers the
menu and sidebar. These directories are under `ngon_low_poly/`.

Run from the repository root with Blender on your PATH.

```sh
python -m unittest discover -s ngon_low_poly/tests
python build.py
blender -b --factory-startup --python-exit-code 1 --python ngon_low_poly/tests/blender_smoke.py -- dist/ngon_low_poly.zip
```

## Future exploration — normal palettes

A normal palette would give artists direct control over which directions
the mesh uses. One possibility is to extract directions from a reference
mesh and reuse them across several objects. A viewport overlay could color
faces by direction to show which disconnected surfaces share an orientation.

The initial simplification goal is to control the number of directions.
Choosing, editing and sharing a palette can be explored later.
