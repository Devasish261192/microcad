"""Locked JSON schema and validators for geometry_state.json and SLM edit operations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

VALID_TYPES = {"box", "cylinder"}
VALID_OPS = {"union", "cut"}
VALID_EDIT_OPS = {"set_dim", "move_feature", "add_feature", "remove_feature"}

SLM_EDIT_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["op", "target_id"],
    "properties": {
        "op": {"type": "string", "enum": sorted(VALID_EDIT_OPS)},
        "target_id": {"type": "string", "minLength": 1},
        "dim_key": {"type": "string"},
        "value_mm": {"type": "number", "exclusiveMinimum": 0},
        "origin_mm": {
            "type": "array",
            "items": {"type": "number"},
            "minItems": 3,
            "maxItems": 3,
        },
        "feature_type": {"type": "string", "enum": sorted(VALID_TYPES)},
        "bool_op": {"type": "string", "enum": sorted(VALID_OPS)},
        "dims_mm": {"type": "object"},
    },
    "additionalProperties": False,
}


def validate_geometry_state(state: dict[str, Any]) -> None:
    """Raise ValueError if geometry_state.json violates the locked contract."""
    if not isinstance(state, dict):
        raise ValueError("geometry_state must be a JSON object.")
    if state.get("units") != "mm":
        raise ValueError(f"Expected units='mm', got {state.get('units')!r}.")
    features = state.get("features")
    if not isinstance(features, list) or not features:
        raise ValueError("geometry_state.features must be a non-empty list.")

    seen_ids: set[str] = set()
    for feat in features:
        fid = feat.get("id")
        if not fid or not isinstance(fid, str) or fid in seen_ids:
            raise ValueError(f"Invalid or duplicate feature id: {fid!r}")
        seen_ids.add(fid)

        ftype = feat.get("type")
        if ftype not in VALID_TYPES:
            raise ValueError(f"Unsupported feature type {ftype!r} in {fid}.")
        if feat.get("op") not in VALID_OPS:
            raise ValueError(f"Unsupported boolean op {feat.get('op')!r} in {fid}.")

        dims = feat.get("dims_mm", {})
        if not isinstance(dims, dict) or not dims:
            raise ValueError(f"Missing dims_mm in {fid}.")
        for k, v in dims.items():
            if not isinstance(v, (int, float)) or v <= 0:
                raise ValueError(f"Dimension {fid}.{k} must be > 0, got {v!r}.")

        origin = feat.get("origin_mm")
        if not isinstance(origin, list) or len(origin) != 3:
            raise ValueError(f"origin_mm in {fid} must be [x, y, z].")


def apply_edit_op(state: dict[str, Any], edit: dict[str, Any]) -> dict[str, Any]:
    """Apply a validated SLM edit operation to geometry_state and return updated state."""
    op = edit.get("op")
    target_id = edit.get("target_id")
    if op not in VALID_EDIT_OPS or not target_id:
        raise ValueError(f"Invalid edit op: {edit}")

    updated = json.loads(json.dumps(state))
    features = updated["features"]
    idx = next((i for i, f in enumerate(features) if f["id"] == target_id), None)

    if op == "set_dim":
        if idx is None:
            raise ValueError(f"Target feature {target_id!r} not found.")
        dim_key = edit["dim_key"]
        val = float(edit["value_mm"])
        if dim_key not in features[idx]["dims_mm"]:
            raise ValueError(f"Dimension {dim_key!r} not on {target_id!r}.")
        features[idx]["dims_mm"][dim_key] = val

    elif op == "move_feature":
        if idx is None:
            raise ValueError(f"Target feature {target_id!r} not found.")
        features[idx]["origin_mm"] = [float(x) for x in edit["origin_mm"]]

    elif op == "add_feature":
        if idx is not None:
            raise ValueError(f"Feature {target_id!r} already exists.")
        features.append(
            {
                "id": target_id,
                "type": edit["feature_type"],
                "op": edit.get("bool_op", "union"),
                "dims_mm": edit["dims_mm"],
                "origin_mm": edit.get("origin_mm", [0.0, 0.0, 0.0]),
            }
        )

    elif op == "remove_feature":
        if idx is None:
            raise ValueError(f"Target feature {target_id!r} not found.")
        features.pop(idx)

    validate_geometry_state(updated)
    return updated


def load_geometry_state(path: Path) -> dict[str, Any]:
    """Load and validate a geometry_state.json file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    validate_geometry_state(data)
    return data
