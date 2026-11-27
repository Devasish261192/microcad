"""TC-05 Benchmark Harness: 100 natural-language CAD edit prompts -> JSON + FreeCAD rebuilds."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

from pc_pipeline.cad_builder import run_cad_builder
from pc_pipeline.schema import apply_edit_op, load_geometry_state
from pc_pipeline.slm_cad_cli import infer_edit_gguf, parse_prompt_mock


def generate_100_prompts() -> list[str]:
    """Generate 100 deterministic parametric CAD edit prompts across L-bracket features."""
    prompts: list[str] = []
    targets = [
        ("base_plate", "length", [50, 55, 60, 65, 70, 75, 80, 85, 90, 95]),
        ("base_plate", "width", [30, 35, 40, 45, 50, 55, 60, 65, 70, 75]),
        ("base_plate", "height", [3, 4, 5, 6, 7, 8, 9, 10, 11, 12]),
        ("vertical_wall", "height", [25, 30, 35, 40, 45, 50, 55, 60, 65, 70]),
        ("mount_hole_1", "radius", [2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0]),
    ]
    verbs = ["set", "change"]
    for verb in verbs:
        for tid, dim, vals in targets:
            for v in vals:
                prompts.append(f"{verb} {tid} {dim} to {v}")
    return prompts[:100]


def run_tc05(
    base_json: Path,
    out_csv: Path,
    model_path: Path | None = None,
    verify_freecad_every: int = 10,
) -> None:
    """Execute 100-prompt TC-05 suite and log JSON validity, FreeCAD rebuilds, and latency."""
    prompts = generate_100_prompts()
    base_state = load_geometry_state(base_json)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    tmp_json = Path("out_cad/tc05_tmp_state.json")
    tmp_json.parent.mkdir(parents=True, exist_ok=True)

    json_ok = 0
    cad_checked = 0
    cad_ok = 0

    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["idx", "prompt", "json_valid", "cad_checked", "cad_valid", "latency_ms"]
        )
        writer.writeheader()

        for i, prompt in enumerate(prompts, start=1):
            t0 = time.perf_counter()
            j_valid = False
            c_checked = False
            c_valid = False

            try:
                edit_op = (
                    infer_edit_gguf(model_path, prompt, base_state)
                    if model_path
                    else parse_prompt_mock(prompt, base_state)
                )
                updated = apply_edit_op(base_state, edit_op)
                j_valid = True
                json_ok += 1

                if i % verify_freecad_every == 0 or i == len(prompts):
                    c_checked = True
                    cad_checked += 1
                    tmp_json.write_text(json.dumps(updated, indent=2), encoding="utf-8")
                    run_cad_builder(tmp_json, Path("out_cad/tc05_tmp"))
                    c_valid = True
                    cad_ok += 1
            except Exception as exc:
                print(f"[TC-05 #{i}] FAIL: {exc}", file=sys.stderr)

            lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            writer.writerow(
                {
                    "idx": i,
                    "prompt": prompt,
                    "json_valid": j_valid,
                    "cad_checked": c_checked,
                    "cad_valid": c_valid,
                    "latency_ms": lat_ms,
                }
            )

    json_pct = 100.0 * json_ok / len(prompts)
    cad_pct = 100.0 * cad_ok / max(1, cad_checked)
    print(
        f"TC-05_DONE: JSON={json_ok}/{len(prompts)} ({json_pct:.1f}%) | "
        f"FreeCAD={cad_ok}/{cad_checked} ({cad_pct:.1f}%) -> {out_csv}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TC-05 100-prompt SLM/FreeCAD benchmark")
    parser.add_argument("--base", type=Path, default=Path("pc_pipeline/sample_geometry_state.json"))
    parser.add_argument("--out", type=Path, default=Path("experiment_logs/benchmarks/TC05_slm_grammar_accuracy.csv"))
    parser.add_argument("--model", type=Path, default=None, help="Optional Qwen 2.5 Coder GGUF path")
    parser.add_argument("--cad-every", type=int, default=10, help="Verify FreeCAD rebuild every N prompts")
    args = parser.parse_args()
    run_tc05(args.base, args.out, model_path=args.model, verify_freecad_every=args.cad_every)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
