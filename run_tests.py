"""Run planar modeling regressions in isolated Blender processes."""
import argparse
from itertools import product
from pathlib import Path
import subprocess
import sys

from build import build

ROOT = Path(__file__).resolve().parent
TESTS = ROOT / "ngon_low_poly" / "tests"
FIXTURES = ROOT / "test_geometry"


def cases():
    yield "smoke", None, ("dist/ngon_low_poly.zip",)
    for name in ("preview", "modeling", "shortcuts", "status", "contact", "icosphere", "replacement", "grab",
                 "dissolve", "box", "brush", "ratios", "randomized", "sequences", "relax"):
        yield name, None, ()
    for name in ("complex_edge", "blocked edge move"):
        yield "blocked_edge", name, ()
        yield "region_merge", name, ()
    yield "region_merge", "face pair merge", ()
    yield "concave", "concave_failure", ()
    for flags in ((), ("--project",)):
        yield "planarize", "incompatible planes", flags
    for flags in ((), ("--active",)):
        yield "merge", "mereg_face_failure", flags
        yield "merge_split", "face merge split broken adjacent", flags
    for name in ("alternate", "face_rotate"):
        yield name, "face rotate", ()
    for name in ("rotate split", "merge crossing"):
        if not (FIXTURES / (name + ".blend")).is_file():
            print(f"Skipping optional local fixture {name}.blend")
        elif name == "rotate split":
            yield "rotate_split", name, ()
        else:
            for values in product(("", "--edge"), ("", "--fixed"), ("", "--active")):
                yield "merge_crossing", name, tuple(filter(None, values))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", default="blender", help="Blender executable")
    parser.add_argument("--reload", action="store_true", help="Also test the development installation")
    args = parser.parse_args()
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(TESTS)],
                   check=True, cwd=ROOT)
    build()
    checks = list(cases())
    if args.reload:
        checks.append(("reload", None, ()))
    for i, (name, fixture, flags) in enumerate(checks, 1):
        cmd = [args.blender, "-b", "--factory-startup", "--disable-autoexec",
               "--python-exit-code", "1"]
        if fixture:
            cmd.append(str(FIXTURES / (fixture + ".blend")))
        cmd.extend(["--python", str(TESTS / f"blender_{name}.py")])
        if flags:
            cmd.extend(["--", *flags])
        print(f"[{i}/{len(checks)}]", name, fixture or "", *flags, flush=True)
        subprocess.run(cmd, check=True, cwd=ROOT)
    print(f"Passed {len(checks)} background Blender checks")


if __name__ == "__main__":
    main()
