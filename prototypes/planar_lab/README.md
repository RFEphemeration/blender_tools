# Planar Lab

From the repository root run `python prototypes/planar_lab/serve.py` and open [Planar Lab](http://127.0.0.1:8765/). Requires Python and Blender 5.3. Use `--input "path/to/folder"` for a folder of trusted .blend files. The default is planarized/sources. Use `--blender "path/to/blender.exe"` or `--port 8766` as needed.

The recipe starts with the manual torus experiment. Adjust the random offset for your mesh scale, then try Decimate and Limited dissolve together. Area measures the fraction of surface covered by faces with five or more corners. Check the non-planar count before using the result. The optional add-on Simplify pass can take time and starts disabled.

Drag to orbit, Shift-drag to pan, scroll to zoom and double-click to reset. Linked views share the camera within a pair. Flat shading, polygon edges and vertex dots help inspect topology independently of materials.

Releasing a slider rebuilds the batch in background Blender. Disable Auto preview to adjust several stages before pressing Update. Each run starts from the sources. Download a single preview or export all successful copies and recipe.json together before stopping the server with Ctrl+C. Runs use temporary disk space until shutdown.

Use small batches of static visible meshes. Inspect exported copies for warped faces, thin parts, intersections and external file links. The viewer displays mesh data without final materials or render effects.

Run `python prototypes/planar_lab/test_lab.py` with Blender on PATH or pass the executable as the first argument.

Use **Add step** to append a stage. Drag its number or use the arrows to reorder. Duplicate copies the settings independently. Remove deletes that step. Reset restores the starting recipe, including Limited dissolve at 12.9 degrees, Make planar, then a second Limited dissolve at 0.1 degrees. The ZIP recipe stores the ordered steps, including disabled ones. Up to 24 steps are supported.

Clean geometry runs after Decimate and again after the fine dissolve. Distances use percentages of median surface edge length in object space. Each pass strips wires and isolated points. Up to three refinement passes try welding nearby points within connected components, collapsing short edges, absorbing flat slivers, dissolving degenerate geometry and removing straight degree-two vertices. Risky passes can be skipped. Repair crossings only rebuilds simple isolated crossed polygons. Shared shell crossings remain for inspection.

Issues colors each face by its highest priority finding. Red marks invalid faces, open or inconsistent edges and problem vertices. Purple marks possible within-piece intersections, yellow narrow triangle faces, blue warping and green contacts between pieces. The overlay uses the combined world-space median and last enabled width. These are diagnostics, not proof of validity. Adjacent faces sharing vertices are excluded from overlap tests. Review intentional wire geometry, UVs and material boundaries before using results.

Run `blender -b --factory-startup --python-exit-code 1 --python prototypes/planar_lab/test_cleanup.py` for cleanup cases.

Apply to filters each step by the original island. Boxy means at least 80% of two-face edges have a normal angle within 6 degrees of zero or 90 by default. Other is the complement, including islands without shared edges. Use matching thresholds for complementary branches. Hover the island count for per-step matches. Islands sharing a route within one mesh are processed together. The metric counts edges equally, so dense coplanar triangulation can bias it.

Enter a recipe name and use Save to store it in this browser. Load local recipe lists saves for the same host and port. Save JSON and Load JSON transfer recipes between browsers. ZIP recipe.json files can also be imported. Files include step order, enabled states, parameters and island filters. They do not contain source models.

Under Make planar, enable **Target face mix** to set face-count percentages for n-gons (five or more corners), triangles and quads. Adjusting one slider divides the remainder proportionally between the other two. The preview reports the achieved percentages after the entire recipe. Disable later stages to inspect this step alone. Older recipes load with targeting disabled.

The optional pass tries tessellation diagonals and joins across shallow edges (up to 15 degrees), with local fitting limited to 8% of median edge length per join. It keeps vertices supporting other polygonal panels anchored. The solver works per object and route, accepts a mix only when the total percentage error decreases, and may miss targets on curved or already damaged meshes. A 100% triangle request also tries triangulating warped polygons. Existing warping and intersections can remain.

### Torus touchup

Enable the optional last step, or add it to an existing recipe. To compare with the original manual torus, run this step alone on a copy. It uses measurements from torus touchup.blend and needs no reference file at runtime. The reference has 89 triangles, 49 quads and 50 n-gons, with 55.4% n-gon area. Of 27 faces with six or more sides, 20 have an inward turn exceeding 10 degrees, totaling 32 such turns.

Concavity weight controls how strongly the search rewards reaching those numbers per face. Zero disables that preference. Max movement is the vertex displacement cap as a percentage of median edge length. Max bend limits which shared edges can be merged or rotated. The pass tries shallow merges, diagonal rotations and splits, accepting improvements in a weighted score. It favors triangles adjoining n-gons, smaller triangle patches and fewer crowded vertices. The search is bounded and greedy. Large meshes can exhaust the candidate budget before trying every edit type. Scores apply per object and island route. The preview shows whole-model statistics after all stages. Check Issues, particularly on inputs with preexisting warped faces or overlaps.

Quad run penalty counts strips of at least three quads connected across opposite edges, including closed loops. Longer strips cost disproportionately more. The control defaults to 250% on new steps. Set it to zero for the original reference score. Older saved steps load at zero. The preview reports the number and maximum length of qualifying strips. A diagonal can break an edit-mesh strip without changing shading if both triangles stay coplanar.

When Torus touchup is the last enabled stage, the two views show its input and output. Compare source switches back to the original asset without recomputing. The report lists accepted edits and explicitly indicates when none were applied. At a quad run penalty of 100% or more, the solver rejects edits that increase the number or maximum length of qualifying strips in a processed mesh. It can split mildly warped quads along their existing tessellation if the resulting triangles pass normal and geometry checks.

Square junction penalty targets interior valence-four vertices regardless of the surrounding polygon types. The count requires all four corner angles to lie within 25 degrees of 90. Click Square junctions to highlight them in both views. Scoring uses a gradual falloff to zero at 35 degrees of deviation. At 100% or above, edits cannot increase the count within the processed group. New touchup stages default to 250%. Previously saved recipes without this parameter load at zero. A new diagonal can interrupt a grid without changing its shading.

Quad group penalty follows shared edges through turns and branches. A vertex-only contact does not connect groups. The updated torus reference retained groups of up to six quads and had no quads bordering three or four others. The score charges one unit per quad beyond six in each group and two per crowded quad. At 100% or above, edits also cannot increase the crowded count or push the largest group beyond the greater of six and its current size. Set the independent run and square penalties to zero to isolate this preference. New steps use 250%. Recipes saved before this control was added load at zero.
