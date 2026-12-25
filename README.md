# blender_tools

Experimental Blender tools for modeling and simplifying low-poly meshes with
planar n-gons.

The artistic goal is to preserve both detailed silhouettes and intricate
lines within the model while reducing shading variation. When many surfaces
share an orientation, they respond similarly to light from the same direction.
Under complex lighting,
this may give the model a more limited color palette, though shadows,
materials and local lighting can still produce variation.

The tools aim to achieve this effect by changing the geometry itself.
Throughout this project, a face normal means the direction determined by
the face's geometry.

## Current status

The repository contains two unfinished Blender operator prototypes.
Neither is ready to use. The following sections describe the intended workflow.

- [Vertex slide](ngon_low_poly/operator_vertex_slide_normals.py) explores
  moving a vertex while preserving the planes of neighboring faces.
- [Vertex rip/merge](ngon_low_poly/operator_vertex_rip_merge_keep_normals.py)
  explores changing local connectivity when a vertex cannot move while
  satisfying all neighboring face planes.

## Editing a face

The artist chooses a face to change. Its neighbors should stay on their
existing planes, even as their outlines change. At a corner shared by three
faces, the two neighboring planes typically intersect along a line. The
vertex slides along that line to meet the edited face's new plane.

| Planned operation | Intended behavior |
| --- | --- |
| Translate face | Offset the face along its normal. Slide all its vertices together along their respective incident edge lines. |
| Rotate face | Rotate the face plane about a pivot and axis. Slide each corner along its edge line until it meets the rotated plane. |
| Merge faces | Bring two adjacent faces onto a common plane and dissolve their shared boundary. Use the active face's normal or the average of both normals. |

For example, moving the top of a tapered box upward should extend the sloping
side edges and change the size of the top face. The side faces keep their
original slopes.

Some edits leave no single point where all required planes meet. The
vertex rip/merge work is intended to handle these cases. Open questions
include when to change connectivity and where to place the merged plane
when averaging normals.

## Simplifying a mesh

The planned simplifier has two targets for the whole mesh.

- **Vertex count** controls geometric complexity.
- **Distinct face normal count** controls the number of surface orientations.
  Two disconnected faces pointing in the same direction count once, even
  if they lie on different planes. Opposite directions count separately.

The simplifier should evaluate both targets together. An edge collapse may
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

An important test is whether a model can retain both its silhouette and
interior linework with relatively few normal directions. Questions to
explore include how
to measure directional equality in floating-point geometry and how to
balance the targets when meeting both would distort the model.

## Future exploration — normal palettes

A normal palette would give artists direct control over which directions
the mesh uses. One possibility is to extract directions from a reference
mesh and reuse them across several objects. A viewport overlay could color
faces by direction to show which disconnected surfaces share an orientation.

The initial simplification goal is to control the number of directions.
Choosing, editing and sharing a palette can be explored later.
