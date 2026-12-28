"""Exercise the real Blender worker and export without project fixtures."""
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from serve import STAGES, build, checked


def smoke(blender):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "sample.blend"
        subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1",
                        "--python-expr", "import bpy; bpy.ops.wm.read_factory_settings(use_empty=True); "
                        "bpy.ops.mesh.primitive_torus_add(major_segments=18, minor_segments=12); "
                        f"bpy.ops.wm.save_as_mainfile(filepath={str(source)!r})"], check=True)
        original = source.read_bytes()
        recipe = [dict(stage=name, enabled=enabled, **{a[0]: a[2] for a in fields})
                  for name, enabled, fields in STAGES]
        recipe.insert(6, dict(recipe[4], angle=0.1))
        ref = next(s for s in recipe if s['stage']=='Torus touchup')
        styled = [*recipe[:-1], dict(ref,enabled=True)]
        for steps in ([], recipe, [recipe[1], recipe[0]], styled):
            settings = checked(steps)
            assert settings == steps
            result = build(blender, [str(source)], root, settings)
            model = result["models"][0]
            assert "error" not in model, model.get("error")
            assert (model["before"]["stats"] != model["after"]["stats"]) == bool(steps)
            if steps == recipe:
                baseline = model['after']
            elif steps == styled:
                assert model['prior'] == baseline
                assert model['touchup'] and model['after']['edges'] != baseline['edges']
                for key in ('runs','longest'):
                    assert model['after']['stats']['profile'][key] <= baseline['stats']['profile'][key]
            folder = root / result["run"]
            with zipfile.ZipFile(folder / "models.zip") as archive:
                assert json.loads(archive.read("recipe.json")) == steps
                if steps in (recipe,styled):
                    assert model["after"]["stats"]["ngons"] > 0
                elif steps:
                    assert model["after"]["stats"]["faces"] == 18 * 12 * 4 * 2
                assert archive.read("sample-planar.blend") == (folder / "0.blend").read_bytes()
            assert source.read_bytes() == original


if __name__ == "__main__":
    smoke(sys.argv[1] if len(sys.argv) > 1 else shutil.which("blender") or "blender")
