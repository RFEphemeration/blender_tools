"""Build a legacy Blender add-on ZIP using only the standard library."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED


def build():
    root = Path(__file__).resolve().parent
    package = root / "ngon_low_poly"
    output = root / "dist" / "ngon_low_poly.zip"
    output.parent.mkdir(exist_ok=True)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in sorted(package.rglob("*.py")):
            if "tests" not in path.relative_to(package).parts:
                archive.write(path, path.relative_to(root))
        archive.write(root / "LICENSE", "ngon_low_poly/LICENSE")
    print(output)


if __name__ == "__main__":
    build()
