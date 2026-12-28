# Planar asset conversion experiment

Run from the repository root in a disposable Blender process. Blender 5.3.1 was used for the examples. The script imports the add-on from this checkout. Installation is unnecessary.

```powershell
$blender = "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python prototypes/planar_batch.py -- --examples --output planarized
& $blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python prototypes/planar_batch.py -- --input planarized/sources --output dist/replay --seed 55
```

Use a fresh destination for each recipe. The examples command generates both source files in a new sources subfolder and runs geometric acceptance checks. The folder command processes top-level .blend files in filename order, one model per file. Each result includes a .blend copy, a JSON report and a 720 × 600 PNG rendered from the reopened file. Studio objects exist only during rendering. A failed verification can leave an incomplete output set. Check the log for Verified and the final exit status.

## Scope

Use visible, static, closed meshes in Object Mode in the active scene. Prepare applied-scale copies with consistent outward winding. Keep each structural piece as its own object. The script retains the collection hierarchy and materials by saving a copy of the file and processes each mesh object independently. Linked mesh users get separate mesh data. There is no collection filter. Avoid mixed scenes, hidden assets, rigs, instances, modifiers, linked libraries, shape keys, open surfaces and animation. Check texture mapping separately after topology edits. Files referencing external resources still need those resources. Use Blender to prepare other formats as .blend copies first.

## Recipe

| Stage | Default | Purpose |
| --- | --- | --- |
| Triangulate | Beauty | Establish explicit triangles and a quality baseline. |
| Regularize | --passes 2 --angle 26 | Pair triangles across eligible flat diagonals. Split long opposite sides, bisect remaining skinny triangles and try local edge flips. Reject a worse lower tail or unnecessary growth. |
| Randomize | --seed 55 --density .35 --noise .08 --crease 38 | Offset sampled vertices along normals up to a fraction of the shortest incident edge. Pin seams, material boundaries and sharp features at this stage. Random streams depend on object names. |
| Limited dissolve | --dissolve 5 | Combine shallow neighbors. Preserve seam, sharp, material and UV delimiters. |
| Planarize | Automatic | Fit shared vertices using the add-on's plane relaxation. Retry the dissolve at 70% and 40% of the angle if validation fails. |
| Simplify | --vertices .86 --faces .62 --normals .53 --merge 15 --shape 3 --steps 200 --batch 8 | Use the same planner as Planar Modeling. Ratios refer to each object's post-fit counts. Targets are preferences. |
| Validate | --volume .075 | Reject changes exceeding 7.5% net signed volume drift per object. Check closure, vertex fans, winding, planarity, component Euler characteristics and nonadjacent surface intersections. |

Angles are degrees. Stages run on copies and rejected stages retain their previous geometry. See skipped and retries in each object's record. Dissolve reports the trial before plane fitting. Reports include world-space totals and local per-object figures. Direction counting uses 0.1° tolerance. Quality uses the minimum angle of each tessellated triangle, including Blender's internal tessellation of n-gons. The minimum and tenth percentile are useful alongside the number below 15°. A narrow tessellation triangle need not correspond to a separate selectable face.

## Findings

With the default seed the torus regularization improved the tenth percentile from 22.5° to 31.3°. Plain midpoint subdivision preserves the original angles. On the gate, triangles below 15° fell from 147 of 1,888 to 95 of 2,382 during regularization. Dissolve and Simplify can reintroduce thin triangles. The final gate has a minimum angle of about 0.019° and needs inspection before triangle export.

The generated examples test a closed torus with Euler characteristic zero and sampled clearance through the hole. The gate has 20 individually closed components with Euler characteristic two each. Rays check the central opening and surface overlaps check post, sleeve, foot, tie, capital, lintel, strut and crown contacts. These checks are specific to the examples. General assets need their own landmarks. Volume and topology alone cannot verify a silhouette, cross-object fit or visual quality.

Sparse noise creates more varied facets but increases direction counts on symmetric primitives. For a restrained variant, compare --density 0 and --noise 0 against the default. A useful next quality gate would compare silhouette deviation and normal reuse across variants under the same lights and reject severe tessellation regressions before choosing one. Review the result by eye before using it in production.
