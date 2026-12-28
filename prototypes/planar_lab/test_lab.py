"""Exercise the real Blender worker and export without project fixtures."""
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
        recipe = {field[0]: field[2] for stage in STAGES for field in stage[2]}
        for enabled in ([False] * len(STAGES), [stage[1] for stage in STAGES]):
            settings = checked(dict(recipe, enabled=enabled))
            result = build(blender, [str(source)], root, settings)
            model = result["models"][0]
            assert "error" not in model, model.get("error")
            assert (model["before"]["stats"] != model["after"]["stats"]) == any(enabled)
            folder = root / result["run"]
            with zipfile.ZipFile(folder / "models.zip") as archive:
                assert "recipe.json" in archive.namelist()
                assert archive.read("sample-planar.blend") == (folder / "0.blend").read_bytes()
            assert source.read_bytes() == original


if __name__ == "__main__":
    smoke(sys.argv[1] if len(sys.argv) > 1 else shutil.which("blender") or "blender")
