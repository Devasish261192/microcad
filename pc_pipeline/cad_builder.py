"""Headless FreeCAD (freecadcmd) compiler: geometry_state.json -> .FCStd, .DXF, .OBJ."""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def find_freecadcmd() -> str:
    """Locate freecadcmd executable on PATH or standard Windows install paths."""
    on_path = shutil.which("freecadcmd") or shutil.which("FreeCADCmd")
    if on_path:
        return on_path

    if os.name == "nt":
        for base in [
            r"C:\Program Files\FreeCAD*\bin\freecadcmd.exe",
            r"C:\Program Files (x86)\FreeCAD*\bin\freecadcmd.exe",
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "FreeCAD*", "bin", "freecadcmd.exe"),
        ]:
            matches = sorted(glob.glob(base), reverse=True)
            if matches:
                return matches[0]

    raise FileNotFoundError("freecadcmd not found. Install FreeCAD 1.0+ or add it to PATH.")


def _build_in_freecad(state_path: Path, out_dir: Path) -> None:
    """Execute CSG solid construction and export inside FreeCAD's embedded Python."""
    import FreeCAD  # type: ignore
    import Mesh  # type: ignore
    import Part  # type: ignore
    import importDXF  # type: ignore

    state = json.loads(state_path.read_text(encoding="utf-8"))
    part_name = state.get("part_name", "MicroCAD_Part")
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = FreeCAD.newDocument(part_name)
    solid: Part.Shape | None = None

    for feat in state["features"]:
        ftype = feat["type"]
        op = feat["op"]
        dims = feat["dims_mm"]
        ox, oy, oz = [float(v) for v in feat["origin_mm"]]
        pos = FreeCAD.Vector(ox, oy, oz)

        if ftype == "box":
            shape = Part.makeBox(float(dims["length"]), float(dims["width"]), float(dims["height"]), pos)
        elif ftype == "cylinder":
            shape = Part.makeCylinder(float(dims["radius"]), float(dims["height"]), pos)
        else:
            raise ValueError(f"Unsupported feature type: {ftype}")

        if solid is None:
            if op != "union":
                raise ValueError("First feature must have op='union'.")
            solid = shape
        elif op == "union":
            solid = solid.fuse(shape)
        elif op == "cut":
            solid = solid.cut(shape)

    if solid is None or not solid.isValid() or len(solid.Solids) < 1:
        raise RuntimeError("Generated FreeCAD shape is invalid or non-manifold.")

    part_obj = doc.addObject("Part::Feature", part_name)
    part_obj.Shape = solid
    doc.recompute()

    fcstd_path = out_dir / f"{part_name}.FCStd"
    obj_path = out_dir / f"{part_name}.OBJ"
    dxf_path = out_dir / f"{part_name}.DXF"

    doc.saveAs(str(fcstd_path))
    Mesh.export([part_obj], str(obj_path))

    # Project 2D top-view wireframe edges for DXF blueprint export.
    importDXF.export([part_obj], str(dxf_path))

    bbox = solid.BoundBox
    print(
        f"CAD_OK: {part_name} | Vol={solid.Volume:.2f} mm^3 | "
        f"BBox=({bbox.XLength:.1f} x {bbox.YLength:.1f} x {bbox.ZLength:.1f}) mm"
    )
    print(f"Exported: {fcstd_path}, {obj_path}, {dxf_path}")


def run_cad_builder(state_path: Path, out_dir: Path) -> None:
    """Invoke freecadcmd headlessly to compile geometry_state.json."""
    from pc_pipeline.schema import load_geometry_state

    load_geometry_state(state_path)
    fc_cmd = find_freecadcmd()
    env = os.environ.copy()
    env["MICROCAD_STATE_JSON"] = str(state_path.resolve())
    env["MICROCAD_OUT_DIR"] = str(out_dir.resolve())

    res = subprocess.run(
        [fc_cmd, str(Path(__file__).resolve())],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.stdout:
        print(res.stdout.strip())
    if res.returncode != 0 or "CAD_OK:" not in res.stdout:
        raise RuntimeError(f"freecadcmd failed (code={res.returncode}):\n{res.stderr}\n{res.stdout}")


def main() -> int:
    # When invoked inside freecadcmd.exe, FreeCAD module is already importable.
    if "FreeCAD" in sys.modules or os.environ.get("MICROCAD_STATE_JSON"):
        state_env = os.environ.get("MICROCAD_STATE_JSON")
        out_env = os.environ.get("MICROCAD_OUT_DIR", "out_cad")
        if state_env:
            _build_in_freecad(Path(state_env), Path(out_env))
            return 0

    import argparse

    parser = argparse.ArgumentParser(description="Compile geometry_state.json via headless FreeCAD.")
    parser.add_argument("state_json", type=Path, help="Path to geometry_state.json")
    parser.add_argument("--out-dir", type=Path, default=Path("out_cad"), help="Output directory")
    args = parser.parse_args()

    try:
        run_cad_builder(args.state_json, args.out_dir)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if os.environ.get("MICROCAD_STATE_JSON") and __name__ != "pc_pipeline.cad_builder":
    _build_in_freecad(
        Path(os.environ["MICROCAD_STATE_JSON"]),
        Path(os.environ.get("MICROCAD_OUT_DIR", "out_cad")),
    )


if __name__ == "__main__":
    raise SystemExit(main())
