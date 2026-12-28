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
Enable **N-Gon Planar Modeling**. Edit a single mesh and open **Planar Modeling**
in the 3D View sidebar or **Mesh > Planar Modeling**.

### Planar Modeling tab

In Object and Edit Mode the bottom status bar shows **Normals** and
**Non-planar** for the active mesh. Normals counts distinct face directions
using Simplify's default 0.1° tolerance. Non-planar counts polygons that
fail the add-on's planarity check. Hidden faces and faces without a valid
normal are excluded. The counts use the base mesh before modifiers.

Press N in the viewport and choose **Planar Modeling**. With this tab
visible, G moves selected faces, edges or a vertex. R rotates
selected faces or one edge. **Allow Topology Changes** chooses the adaptive G/R
variants for faces, edges and vertices. M merges a connected face selection or offers **At Last** and **At Center** for vertices.
F connects two nonadjacent corners of a planar face. Outside diagonals are rejected.
V rips a vertex, Ctrl+X dissolves a vertex or edge and Ctrl+B cuts a
corner or edge (Ctrl+Shift+B also works). Unsupported selections pass
through to Blender. Hide the sidebar or switch tabs to get normal key
behavior back. The add-on removes its keymap entries when disabled.

After Cut and Slide, Merge, or Dissolve, G and R act on the new face
even in Edge Select mode.
Selecting its perimeter manually restores edge movement.

### Moving and rotating faces

In Face Select mode, **G** moves a single face along its normal. With
multiple faces selected, it moves their planes along the active face's
normal. Drag in the projected direction of that normal, or horizontally
when looking straight at the face. Press G first, then hold **Alt** over a neighboring face to slide
the selection parallel to it. Within eight pixels of a boundary edge or
an edge leaving the selection, Alt picks the edge direction instead.
Release Alt to resume normal movement. Confirm while holding Alt to keep
the slide. F9 exposes a signed distance for an edge or U/V for a plane.

**R** rotates the selected planes together. Dynamic tilt uses the transform orientation. Choose Normal for the active face. X, Y and Z lock the axis. **Individual Origins**
uses one center per disconnected selection, keeping shared corners together.
Boundary corners follow the intersections with the unselected planes, so
the outlines of selected faces can change. With topology changes enabled,
a crowded corner can split. Single-face Alt slides use the separate rail
or face-plane constraint.
A blocked confirmation leaves the drag adjustable.

### Moving edges and vertices

In Edge or Vertex Select mode, tap G to cycle through the three modes.
A fourth G returns to the first mode without ending the drag. Each mode starts
at the current mouse position. Each switch discards the previous preview and starts from the original mesh.

| Edge | Vertex | Movement |
| --- | --- | --- |
| GG | G | Push/pull follows the mouse. With **Allow Topology Changes**, it can split bent faces. X, Y or Z locks to a local axis. D toggles normal motion (the bisector for one edge). Hold Ctrl during an unlocked vertex drag to snap to a visible vertex or edge of the island. Endpoints take priority. A distant weld can collapse the connecting strip. |
| G | GG | Point toward an incident edge to slide a vertex. For multiple edges, drag along the projected rails. Each corner follows the component of the drag along its rail. Drag back through the start to extend. Hold Ctrl to snap endpoints or weld a collapsing edge at a true rail intersection. Welding requires topology changes. |
| GGG | GGG | Move freely in the view plane. X, Y or Z restrict movement to a local axis. Press the same axis again to release it. |

For push/pull, press **G** on a vertex or **GG** on an edge and then hold **Alt** to move parallel
to the face under the pointer. Any visible face on the selected island can supply
the direction, including a face that touches only one end of the edge or
a separate piece of a split panel. To switch planes, release Alt,
point at another face and press Alt again. Picking uses the original
face boundaries. If the pointer misses, the active incident face takes
priority when visible, followed by the most face-on plane.
While Alt is held, **cyan** marks a direct pick and **amber** marks a
fallback. The overlay outlines the original face, even if it becomes
occluded or split. The viewport header also shows the source face index.
The plane extends beyond the polygon boundary. Release Alt to restore
the previous constraint.

In **Adjust Last Operation** (F9), **Face Plane (Alt)** lists the original
incident faces, any additional faces picked during the drag, and **Off**.
Switching faces reuses the same **Offset U**
and **Offset V** distances in the new plane. U follows the projection of
local X onto the face (local Y when X is almost perpendicular to it).
V is the face normal crossed with U. These are local distances, independent
of the mesh's UV map.

In vertex **GG**, point toward the edge you want to extend, hold **Alt** and
drag back past the starting vertex. Alt locks the rail. You can also
hold Alt before moving and drag away from the neighboring vertex.
Confirm while holding Alt. The opposite endpoint still requires Ctrl
to weld. A negative vertex factor extends the edge, including at -1.

During edge slide, press **P** to preview the full result, including neighbor
repairs, splits and welds. Press **P** again for a faster preview of just the
sliding vertices. The setting starts off and lasts for the Blender session.

For **single-edge G**, drag left or right to choose the rails. Drag through
the starting position to extend along those same rails. For one or more
edges, hold Alt to reselect rails and release to keep the new choice.
In F9, **Extend Rails** reverses travel along the chosen side. An edge
extension is limited to one rail length and never welds at that limit.

During push/pull, free move, face or edge rotation, or Cut and Slide, type a decimal
value for an exact preview. In slide mode, type a slide factor such as .5 for
halfway. Point toward a rail for a vertex (-100 to 1). For edges, the sign
chooses the side (-1 to 1). A slide to the neighbor welds with topology changes enabled.
Distances use local mesh units and angles use degrees. For a dynamic
direction, drag first or choose X, Y or Z. Minus toggles the sign.
Backspace edits the value and clearing it restores mouse control.
Typing overrides snapping. If the requested value exceeds travel,
edit it or cancel. Enter cannot accept a shorter move by mistake.

### Fixed planes

G and R transform the selected face planes. On a group, G uses the
active normal. R uses the chosen pivot and axis. At a constrained corner
the plane intersection determines the result.

Merge, G and R use a representative plane for a warped n-gon. Its normal
is the normalized sum of oriented triangle area vectors. Interior edges
cancel, so changing the diagonal gives the same direction. The plane
passes through the mean of the polygon's vertices. A collapsed or folded
boundary with cancelling area vectors has no reliable direction.

The solver tries exact intersections first. When those conflict, the
local fit keeps the target and planar neighboring n-gons fixed. Warped
neighbors influence corner positions less as their deviation grows
relative to face size. Triangles can hinge. An already warped neighbor
may stay warped, and a topology-enabled edit can split a panel when the
intact fit fails. **Lock Neighbor Normals** keeps merge constraints strict.

Adaptive single-face moves can trim or extend neighbors, split corners,
and exchange contacts. If a direct move fails, a bounded retry can resolve
an initial corner split before continuing. The solver stops when continuing
would require a shelf or an invalid surface.

Hold Ctrl during adaptive face translation or a planar cut to snap the
moving plane to a nearby vertex contact. The header shows a successful snap.
Release Ctrl before confirming to return to the unsnapped position.

Confirm with Enter or left click. Esc restores the original mesh. After
a slide or free move the tool holds the moved vertices fixed and tries to flatten
every face touching them, including faces sharing only one corner. With
topology changes enabled, the tool can split bent panels if that fit fails.
Unmoved portions of previously warped faces can retain their original warp.
If repair fails, a valid move is kept with a warning. If an adaptive
GGG move would flip a face or collapse an edge, confirmation tries a
shorter planar move along the same direction. When **Planar limit**
appears, the preview includes fitted neighbors and any panel splits.
Adjust from there, confirm again to accept, or press Esc to cancel.
Numeric offsets still require a valid endpoint.

Adaptive vertex and edge-chain push/pull with a mouse offset tries a
local planar fit before splitting. Selected points stay at the requested
positions. Other vertices of bent incident panels may shift by up to half
the grab distance. Vertices of intact incident panels stay fixed, and
outside n-gons constrain the correction. Normal extrusion and explicit
welds use the direct split path. Slide and free move use their own local
fit without that distance cap. A single manifold edge uses its supporting
planes first when possible.

**Min Face Width** defaults to zero (off). Set a distance in mesh-local
units to discourage slivers during adaptive transforms. For a triangle
this measures the shortest altitude. For other panels it checks the
smallest span perpendicular to a boundary edge. A narrow region of a
larger concave polygon can still escape this check. Existing thin faces
can remain if they do not get narrower. Rotation can try a different
corner fit or split before limiting travel.

Expand **Blender Tools** at the bottom for Blender's native **Make Faces
Planar**, **Limited Dissolve**, and **Decimate Geometry**. These act on the
selection using Blender's own settings. Use F9 to adjust the result. The
add-on's **Make Planar** above offers neighbor-plane constraints, and its
**Simplify** counts normal directions across the selected islands.

Try the tools on a duplicate first. On a default cube, select only the top
face and run **Translate Face Along Normal**. Move the mouse right until
the viewport header reads +0.5, then click to confirm. Try **Rotate Face
Plane** and press X to tilt around the local X axis. The sides should stay
vertical. Distances, axes and pivot coordinates are in object space.

### Interactive controls

Merge Faces, Transfer Face Normal, Dissolve and Make Planar apply immediately.
Adjust settings in the bottom-left **Adjust Last Operation** panel or press
**F9**. Adjustments replace the result in a single undo step. Ctrl-click a
tool button to choose settings before applying. Simplify opens in the viewport.
Orbit with MMB, pan with Shift+MMB and zoom with the wheel. Press Tab to
adjust settings, then choose **Compute Preview**. Dragging sliders runs no
mesh calculations. Enter or left-click accepts the preview.
Simplify operates on entire selected islands. Deselect everything to include
all visible islands. Hidden disconnected islands are left alone.
Esc or right-click restores the original mesh.
Corner Slide and Rip accept typed local offsets, horizontal motion, Shift for fine control and
Enter or left-click to accept. Two adjacent vertices preview a weld to
the last selected vertex.

For **Rip**, select a face, hover over one of its corners and press **V**
with the Planar Modeling sidebar open. When several faces are selected,
the last face you selected is active. V uses its nearest corner unless a
vertex on that face is already the active element. For the sidebar button,
select the face, press **1** for vertex mode and click the corner without
Shift. Rip needs a closed corner with at least four incident edges.

F9 shows the settings for the current grab mode. A positive Slide Factor
moves toward the chosen neighbor. For an edge, negative values choose
the other side. In vertex slide, **Slide Toward** picks a connected edge
by direction. For vertex push/pull, clear the local offset to adjust
**Normal Distance** instead.

- Drag along the projected face normal. When looking straight at a face, drag right to increase the offset.
- Face and edge rotation use Blender's **Transform Pivot Point** at the
  start of the gesture. With left-click selection, use Shift+right-click
  to place the 3D cursor. To rotate about a particular corner, select the
  vertex alone, press Shift+S and choose **Cursor to Selected**. Select
  the face, set the pivot to **3D Cursor** using the period key menu,
  then press R. **Active Element** uses the last active vertex, edge
  midpoint or face center. **Bounding Box Center** uses the local bounds.
  **Median Point** and **Individual Origins** use the center of the single
  face or edge. F9 retains the captured pivot in object coordinates.
- Rotation starts in dynamic mode. The pointer starts at the pivot
  (the selection center if the pivot is offscreen). The mouse angle chooses the direction around the orientation's Z axis.
  Distance controls pitch (45° at 220 pixels and 180° at 880 pixels).
  The solver may reach a geometric limit before the requested angle. Returning to the
  starting position restores the original plane during an unmodified drag. Shift
  changes the effective cursor position for precision work. No button
  needs to stay down.
- Press X, Y or Z to rotate around a local axis using horizontal motion.
  Repeat the axis key or press D to return to dynamic tilt. Shift slows
  subsequent movement without changing the current angle.
- Left-click or Enter confirms. Esc or right-click restores the original
  geometry. If a drag fails validation, the preview searches between zero
  and the requested offset or angle for the furthest valid edit. The header
  marks the limit. You can confirm there or move back into range.
- Hold Ctrl when invoking either tool for numeric settings, including a
  custom rotation pivot. F9 adjusts a confirmed edit. Ctrl+Z undoes it.

| Tool | Selection and settings |
| --- | --- |
| Translate Face Along Normal | Move one face or a group along the active normal. Alt constrains movement to a nearby face or edge. |
| Translate Face with Topology Changes | Slide a single face through supported splits and collapses, or move a group with local panel repair. |
| Rotate Face Plane | Rotate a face or group with the current pivot and an axis or dynamic tilt. |
| Rotate Face with Topology Changes | Rotate one face through supported topology changes or rotate a group and repair neighboring panels. |
| Merge Faces Onto Plane | Select two or more edge-connected faces with one outer boundary. M replaces them with one planar polygon. |
| Transfer Face Normal | Select two or more faces. Choose Active Face or Average to align their normals while keeping the faces separate. |
| Dissolve Vertex to Plane | Select one interior vertex to replace its fan with one planar polygon. Average uses the mean incident normal through the boundary center. |
| Dissolve Edge to Plane | Select one shared edge to merge its faces using the same planes as Merge Faces. |
| Make Faces Planar | Select one or more polygons. Try their original normals first, then jointly adjust incompatible selected planes. |
| Cut and Slide Face | Select a vertex or edge and move right to slide a new bevel face into the mesh. |
| Move Edge / Rotate Edge | Move an edge shared by two faces or rotate a crease with fixed connectivity. |
| Move Edge with Topology Changes / Rotate Edge with Topology Changes | Rebuild surrounding corners as the crease moves. |
| Slide Corner Along Neighbor Planes | Select the face to change, switch to vertex mode and select just one corner. Moving it triangulates the active polygon if needed. |
| Rip or Merge Corner | For Rip, use the same selection at a closed corner with four or more edges. For Merge, select two adjacent vertices, destination last. The weld permits one incident plane to change. |
| Simplify Vertices and Normals | Operates on selected connected islands, or all visible islands if nothing is selected. Set both targets, angular tolerance, shape weight and edit limit. Start with a few steps. |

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
| Merge faces | Bring two adjacent faces onto a common plane and dissolve their shared boundary. Use the active face's normal or the area-weighted average of both normals. |

For example, moving the top of a tapered box upward should extend the sloping
side edges and change the size of the top face. The side faces keep their
original slopes.

Merge removes interior edges and vertices in one operation. **Fewest Faces**
tries both normal modes and counts all resulting faces, including neighboring
splits. Ties favor the active plane. Without an active face it uses Average.
If only one mode succeeds, the operator report identifies the failed
mode and the constraints that blocked its fits. **Active Face** uses the plane of the last selected face. **Average** gives each face normal
weight proportional to its area and needs no active face. For two faces sharing one edge, the
plane passes through that edge. Larger selections use the mean position
of the boundary vertices. A single polygon cannot represent holes,
disconnected regions or a pinched boundary.

Dissolving a shared edge uses the same fit as merging its two faces.
In Average mode, Merge and Dissolve weight each original face normal by its area.
Merge and dissolve try to preserve all neighboring planes first. If those
constraints conflict, adjacent triangles can tilt. Enable **Lock Neighbor
Normals** to cancel instead. Active mode needs an incident active face.
With the lock off, Merge can tilt adjacent panels together to avoid a
crossing. A nearly aligned neighbor sharing three noncollinear boundary
vertices can be fitted to the same plane while retaining its own face.
Turning off **Allow Topology Changes** restricts the edit to
removing the interior of the selection. Neighbors may move but cannot
split. Merge can also leave already warped neighbors warped.
The merged face and previously planar neighbors must remain planar.

**Transfer Face Normal** changes the mesh geometry. **Active Face** keeps
the last selected face fixed. **Average** rotates every selected face,
including the active one, toward the area-weighted mean of the original
normals. Opposing normals that cancel have no average direction.
An isolated target rotates about its center. Connected faces hinge
along shared edges and must end up on a common plane. The operator first
tries to preserve surrounding planes, then allows adjacent triangles and
already warped panels to flex unless **Lock Neighbor Normals** is enabled.
If the constraints would collapse a face, the operation cancels.

### Repairing twisted polygons

Concavity describes the shape of a surface. A separate issue is planarity.
The corners of a twisted quad or n-gon do not lie on one plane.

Select the affected polygons and run **Make Faces Planar**. By default,
**Preserve Neighbor Planes** solves the shared corners simultaneously. This
can move vertices beyond the selection when adjacent polygons are also
twisted. Turn it off to constrain only the selected polygons. This can
change the shape and planarity of adjacent faces.

If the original planes conflict or the exact fit produces an invalid polygon,
the tool iteratively fits planes to selected n-gons and averages the corrections
at shared vertices. Selected triangles can tilt because they are already
planar. With **Preserve Neighbor Planes** enabled, corrections stay parallel
to incident unselected planes. If those constraints leave no room to move,
expand the selection or disable the option. The fallback keeps connectivity
and rejects results that fail planarity or face validation.

Face and edge transforms also reconcile twisted neighbors automatically.
Fixed-connectivity edits follow connected twisted polygons until they reach
planar neighbors. A topology-changing edit rebuilds the connected island
and can adjust twisted faces elsewhere on it. Cancel to restore the input.

If warped neighbors prevent an exact face rotation, the tool can move
just the selected face's corners. Planar neighboring n-gons keep their
planes and adjacent triangles can tilt. Fixed rotation can leave already
warped polygons warped. With topology changes enabled, the tool can split
the bent panels around the moved corners. If the resulting triangles
still have several possible connections at a corner, subsequent rotations
can reuse the local fit even after every face is planar.

### When a corner needs to split

Translate Face Along Normal and Rotate Face Plane keep the existing
connectivity. **Rotate Face with Topology Changes** can split a corner
where several neighboring planes no longer meet the rotated face at one
point. Try tilting a triangular side of a square pyramid and watch the tip.

On a closed convex island with one polygon per plane, the tool recomputes
the solid enclosed by the rotated plane and the remaining planes. On a
default cube, rotate the top around X beyond about 63.4°. One wall
disappears and the top meets the bottom. Reverse the drag before confirming
to bring the wall back. Both rotation tools limit corner travel to ten
times the original face's longest edge to avoid runaway intersections.
Rebuilt corners on the moving face use the nearest original face vertex.
Dragging clamps to the limit. Numeric edits beyond it are rejected.

When one corner reaches a limit during center-based face rotation, the
header shows **corner locked**. The plane pivots through that corner so
the other corners can keep moving. When two corners reach the limit
together along the rotation axis, the face pivots around their shared
line. Drag back to release the lock. Incompatible contacts, a second
obstruction or an explicit custom pivot
can still stop the tilt. The topology-changing version first tries to
resolve a collapse by rebuilding the face.

Concave and open islands use a local solver. Adaptive face moves and tilts
prefer trimming or extending neighboring faces on their original planes.
At a crowded corner the solver can add several vertices, keeping part of
the original corner intact. It can also split first and continue the edit
from the new edges. If those solutions fail, the solver may still fit
nearby panels or split them to keep the gesture moving.
It cannot handle every saddle corner or continue through arbitrary face
collapses. Unsupported drags clamp where possible. Neither solver checks
for collisions between distant faces.

During the drag the original island stays hidden in Edit Mode, so mesh
statistics include both versions. Cancel restores the original. Confirm
replaces that island and may change element indices. Check UVs, vertex
weights and custom attributes after rebuilding. Face materials and smooth
shading are copied, and edges identified by the same two neighboring faces
retain seam and sharp flags.

### Cut and Slide Face

Select one vertex or one edge on a cube and run **Cut and Slide Face**.
Move right to deepen the cut, or back to the starting point to remove it.
The depth is measured perpendicular to the new face. Hold Shift for fine
control. Confirm to leave the new face active for translation or rotation.

The cut needs a closed neighborhood. It starts with the sum of adjacent
face normals. If that direction misses an edge, the tool looks for a
plane crossing all outgoing edges. Where no such plane exists for a
crease, the bevel can taper back to its original endpoints with two
triangular end faces. Tapered cuts stop when their ends meet.

Keep dragging through the first edge collapse. On a cube, a corner cut
starts as a triangle and grows into a hexagon. After confirming, use
**Translate Face with Topology Changes** to continue. Both tools clip
connected geometry as the plane advances into the solid. Concave polygons
can split into several fragments and the cut can create separate closed
pieces. Cuts requiring holes in a single cap remain unsupported.
Reverse the drag before confirming to recover the original
geometry. An outward translation cannot recover every deleted face after
confirmation.

### Moving and rotating a crease

Select one edge shared by two faces. Rotation and parallel movement
require a crease. They transform both planes together and preserve their
angle. Push/pull can also start from a flat seam.

- **Move Edge** starts along the bisector in fixed mode. In adaptive
  mode it follows the cursor. Both faces tilt around their far sides. Try a flat seam to create
  a ridge or valley. In fixed mode, if only triangles meet the endpoints, those triangles
  flex while all other vertices stay fixed. Press **P** on a crease to
  toggle the old parallel move that keeps both normals.
  Press X, Y or Z for a local direction or D for the bisector of the normals.
  Moving parallel to the edge does not change its supporting planes.
- **Rotate Edge** tilts the edge about its midpoint. Move the cursor across
  the edge to tilt it. X, Y and Z switch to fixed local rotation axes.
  Press the axis again or press D to return to dynamic rotation.
- The **with Topology Changes** variants allow corner splits and supported
  collapses while keeping the chosen edge. The same island rebuilding and
  attribute limitations as adaptive face rotation apply.
  Enable **Allow Topology Changes** for **G** in the Planar Modeling tab.
  An inward move can cross successive faces on a closed mesh while the
  selected crease survives. If surrounding
  planes block the move, the tool splits bent panels locally. It keeps
  planar sections together and can retain an already warped portion where
  none of its vertices moved. Complex bends may still need triangles.
  This local fallback does not detect collisions with distant surfaces.

## Sculpt Brushes

In Edit Mode open **N → Planar Modeling → Sculpt Brushes**. Both brushes
paint on the active object's surface regardless of selection. Drag with
the left mouse button to paint. Blue marks the affected faces. Release
to apply the stroke as one undo step. Right-click during a stroke to
discard it. Continue painting on the last committed result. Orbit, pan
and zoom using the usual viewport controls.

- **Simplify** reduces local geometry. The three sliders specify fractions
  of the starting vertex, face and distinct normal counts inside the patch.
  Try 0.75, 0.60 and 0.60 on a dense curved mesh.
- **Facets** triangulates the painted region, displaces interior vertices
  along their normals using seeded noise, then simplifies and merges nearby
  planes. If the patch has no free vertices, the brush adds interior
  points. Ratios refer to the randomized triangles before reduction.
  Press N to change the seed for the next stroke.

| Input | Action |
| --- | --- |
| F, then Alt+wheel | Resize the brush in pixels |
| 1, 2 or 3, then Alt+wheel | Adjust vertex, face or direction ratio |
| 4, then Alt+wheel | Adjust the maximum merge angle |
| 5, then Alt+wheel | Adjust Facets noise relative to local edge length |
| N / Shift+N or right / left arrow | Next / previous Facets seed |
| Ctrl+Z | Exit the brush and undo the last stroke |
| Esc or right-click while idle | Exit the brush |

The status bar shows local vertices, faces and directions as V, F and N.
Hidden geometry is excluded from painting, even on the same island.
Clicking outside the viewport or switching tools ends the brush and keeps
completed strokes. Right-click during painting to discard just that stroke
and keep the brush ready.
The brush follows connected faces near the hit point and stops at seams,
sharp edges and material boundaries. The unpainted rim stays fixed.
Noise falls off toward the cursor radius. Merging is restricted by angle
and planarity, so the requested ratios may not all be achievable. The
brush does not check for collisions with distant geometry. Reduce noise
or paint a smaller patch if validation rejects a stroke.

## Simplifying a mesh

For triangulation cleanup, use **Mesh > Merge by Normal Angle** in the
Planar Modeling sidebar. It merges adjacent planar faces within 1 degree
by default, skipping seams, sharp edges and material boundaries. It may
adjust perimeter positions to fit the averaged plane. It does not target
a vertex count. Use F9 to adjust the angle or enable **Selected Faces
Only**. Ctrl-click to choose those settings before applying.

The simplifier has three targets for the affected islands together.

To halve the vertex count, choose **Ratio** for vertices and enter **0.5**.
Use **Maximum Edits** in Count mode at **0** for an automatic budget
(the number of vertices to remove, with a minimum of five edits). Leave
**Batch Size** at 256. A positive edit budget is a hard cap on the number
of edits, even when applying several at once.

Choose **Count** or **Ratio** separately for each target. Ratios specify
the fraction to retain from the original mesh. For example, 0.5 targets
half the starting count, rounded to the nearest whole number. The direction
baseline uses the current normal tolerance. Counts have a minimum of three
vertices, one face and one direction. Use a face **Count** of zero to
disable that target. The edit budget also accepts a ratio, measured against
the initial vertex count with a minimum of one edit. The preview displays
resolved counts and the result, which can stop short of the targets.

- **Vertex count** controls geometric complexity.
- **Target Faces** enables face reduction when greater than zero. The
  **Face Merge Angle** defaults to 5° and admits coplanar and nearly
  coplanar neighbors even when the normal target is already satisfied.
  Normal reduction can also propose larger changes independently.
- **Distinct face normal count** controls the number of surface orientations.
  Two disconnected faces pointing in the same direction count once, even
  if they lie on different planes. Opposite directions count separately.

The simplifier evaluates the enabled targets together. An edge collapse may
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

When the input includes twisted polygons, the search triangulates them on
a working copy. It replaces the mesh only if the final score improves
on the original. Vertex reduction alone can increase face count in this
case. Set a face target when retaining larger polygons matters.

Batch mode compares longer sequences of edge collapses for substantial
vertex reductions. One strategy follows strips across quads and flat
triangle pairs. Another prioritizes short edges in low-curvature areas
and can triangulate polygons. The score combines fractional excess above
each target with a weighted penalty for vertex displacement.

The remaining search tests batches of independent collapses, face merges
and normal alignments. It can accept the first improving batch and retry
smaller groups when a proposal fails. Retries are bounded on larger meshes.
Use **Batch Size 1** for the slower exhaustive single-edit search. The
search stops when the targets are met, the budget runs out or it finds
no improvement. A vertex reduction can consume the entire budget before
the normal and face targets are reached.

Direction counting groups faces within the angular tolerance of a
representative, starting with the largest faces. Changing tolerance can
change the count without changing the geometry. Shape weight penalizes
movement at each step. It does not directly measure silhouette or shading
error. Preserving interior linework while meeting both targets remains
an artistic and technical question.

### Limits

- The search runs synchronously. Large inputs, very small batches and
  long searches can stall the interface.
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

### Choosing a topology edit path

- For a face, edge or cut that rebuilds a connected island, let the solver
  produce points and polygon loops. `geometry/replacement.py` assigns the
  supporting planes, validates the proposed geometry and removes partially
  built geometry on failure. A split fragment keeps its source face index
  so it inherits the correct target plane and material.
- When moving endpoints bends nearby panels, `geometry/local_patch.py`
  partitions those panels using the original tessellation. It produces
  the same kind of replacement while leaving unrelated warped faces alone.
- `operators/island_preview.py` manages display, selection, cancel and
  confirmation. Solvers can try another proposal before replacing the
  visible preview. Edge edits also check that the selected crease survives.
- For direct BMesh edits such as merge and dissolve, use the trial-copy
  checks in `geometry/topology.py`. Fixed-topology drags can validate
  the affected faces directly. Both paths reuse `validate_patch`.

### Running tests

From the repository root, run `python run_tests.py` with Blender on your
PATH, or pass `--blender "path/to/blender"`. This runs unit tests, builds
the ZIP and exercises it and the working tree in fresh background Blender
processes. Add `--reload` to check an installed development junction.
The saved selections in `rotate split.blend` and `merge crossing.blend`
add extra cases when available under `test_geometry/`. Fixture files are
opened with automatic script execution disabled and are never saved.

The interactive checks use separate factory windows. Run each command
in a disposable session and check the console for the final success line.
The scripts simulate input and quit their own Blender process.

```sh
blender --factory-startup --enable-event-simulate --python ngon_low_poly/tests/blender_window.py
blender --factory-startup --enable-event-simulate --python ngon_low_poly/tests/blender_limits_window.py
```

For a quick smoke check, run the following subset.

```sh
python -m unittest discover -s ngon_low_poly/tests
python build.py
blender -b --factory-startup --python-exit-code 1 --python ngon_low_poly/tests/blender_smoke.py -- dist/ngon_low_poly.zip
blender -b --factory-startup --python-exit-code 1 --python ngon_low_poly/tests/blender_replacement.py
```

The mesh in `test_geometry/complex_edge.blend` retains the original edge
selection and 31 vertices from `blocked edge move.blend`. Eight of the
original 16 warped faces have been flattened. Both scripts use copies.

```sh
blender -b --factory-startup test_geometry/complex_edge.blend --python-exit-code 1 --python ngon_low_poly/tests/blender_blocked_edge.py
blender -b --factory-startup test_geometry/complex_edge.blend --python-exit-code 1 --python ngon_low_poly/tests/blender_region_merge.py
```

## Future exploration — normal palettes

A normal palette would give artists direct control over which directions
the mesh uses. One possibility is to extract directions from a reference
mesh and reuse them across several objects. A viewport overlay could color
faces by direction to show which disconnected surfaces share an orientation.

The initial simplification goal is to control the number of directions.
Choosing, editing and sharing a palette can be explored later.
