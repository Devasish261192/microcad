"""Grammar-constrained terminal SLM bot for closed-loop parametric CAD editing."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from pc_pipeline.cad_builder import run_cad_builder
from pc_pipeline.schema import SLM_EDIT_JSON_SCHEMA, apply_edit_op, load_geometry_state


def parse_prompt_mock(prompt: str, state: dict[str, Any]) -> dict[str, Any]:
    """Deterministic fallback parser for offline/CI testing without GGUF weights."""
    text = prompt.lower().strip()
    m = re.search(
        r"(?:set|change|make)\s+([a-z0-9_]+)\s+(length|width|height|radius)\s+(?:to\s+)?([0-9]+(?:\.[0-9]+)?)",
        text,
    )
    if m:
        return {
            "op": "set_dim",
            "target_id": m.group(1),
            "dim_key": m.group(2),
            "value_mm": float(m.group(3)),
        }
    raise ValueError(f"Mock parser could not parse prompt: {prompt!r}")


def infer_edit_gguf(model_path: Path, prompt: str, state: dict[str, Any]) -> dict[str, Any]:
    """Run Qwen 2.5 Coder GGUF with strict JSON schema constraint via llama-cpp-python."""
    try:
        from llama_cpp import Llama  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "llama-cpp-python is not installed in .venv. Install it or use --mock."
        ) from exc

    llm = Llama(model_path=str(model_path), n_ctx=2048, verbose=False)
    system_msg = (
        "You are a parametric CAD edit compiler. Output ONLY a JSON object matching the schema. "
        f"Current geometry_state.json:\n{json.dumps(state)}"
    )
    resp = llm.create_chat_completion(
        messages=[
            {"role": "system", "content": system_msg},
            {"role": "user", "content": prompt},
        ],
        response_format={"type": "json_object", "schema": SLM_EDIT_JSON_SCHEMA},
        temperature=0.0,
        max_tokens=256,
    )
    content = resp["choices"][0]["message"]["content"]
    return json.loads(content)


def main() -> int:
    parser = argparse.ArgumentParser(description="MicroCAD Grammar-Constrained SLM CLI")
    parser.add_argument("state_json", type=Path, help="Path to geometry_state.json")
    parser.add_argument("--prompt", required=True, help="Natural-language CAD edit instruction")
    parser.add_argument("--model", type=Path, default=None, help="Path to Qwen 2.5 Coder GGUF")
    parser.add_argument("--mock", action="store_true", help="Use deterministic parser (no GGUF)")
    parser.add_argument("--out-dir", type=Path, default=Path("out_cad"), help="CAD output directory")
    parser.add_argument("--no-rebuild", action="store_true", help="Skip FreeCAD rebuild")
    args = parser.parse_args()

    try:
        state = load_geometry_state(args.state_json)
        if args.mock or args.model is None:
            edit_op = parse_prompt_mock(args.prompt, state)
        else:
            edit_op = infer_edit_gguf(args.model, args.prompt, state)

        print(f"SLM Edit Op: {json.dumps(edit_op)}")
        updated = apply_edit_op(state, edit_op)
        args.state_json.write_text(json.dumps(updated, indent=2), encoding="utf-8")
        print(f"Updated -> {args.state_json}")

        if not args.no_rebuild:
            run_cad_builder(args.state_json, args.out_dir)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
