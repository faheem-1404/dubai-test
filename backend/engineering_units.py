"""Dimension-aware engineering measurement & comparison service (Plotline V5).

Enforces:
  - Explicit unit parsing & canonical SI conversion across length, area, angle, and ratio.
  - Incompatible dimensions NEVER convert or pass.
  - Unsupported comparison operators NEVER silently pass.
  - Non-finite / negative (when disallowed) / malformed values NEVER pass.
  - Preserves raw value, raw unit, normalised value, canonical unit, conversion factor, and tolerance.
"""
from __future__ import annotations

import math
from typing import Any

# alias -> (family, canonical_unit, factor_to_canonical, display_symbol)
_UNIT_TABLE: dict[str, tuple[str, str, float, str]] = {
    # Length -> metres (m)
    "mm": ("length", "m", 0.001, "mm"),
    "millimetre": ("length", "m", 0.001, "mm"),
    "millimetres": ("length", "m", 0.001, "mm"),
    "millimeter": ("length", "m", 0.001, "mm"),
    "millimeters": ("length", "m", 0.001, "mm"),
    "cm": ("length", "m", 0.01, "cm"),
    "centimetre": ("length", "m", 0.01, "cm"),
    "centimetres": ("length", "m", 0.01, "cm"),
    "centimeter": ("length", "m", 0.01, "cm"),
    "centimeters": ("length", "m", 0.01, "cm"),
    "m": ("length", "m", 1.0, "m"),
    "metre": ("length", "m", 1.0, "m"),
    "metres": ("length", "m", 1.0, "m"),
    "meter": ("length", "m", 1.0, "m"),
    "meters": ("length", "m", 1.0, "m"),
    "km": ("length", "m", 1000.0, "km"),
    "kilometre": ("length", "m", 1000.0, "km"),
    "kilometres": ("length", "m", 1000.0, "km"),
    "kilometer": ("length", "m", 1000.0, "km"),
    "kilometers": ("length", "m", 1000.0, "km"),
    # Area -> square metres (m2)
    "mm2": ("area", "m2", 1e-6, "mm²"),
    "mm²": ("area", "m2", 1e-6, "mm²"),
    "sq_mm": ("area", "m2", 1e-6, "mm²"),
    "square_millimetres": ("area", "m2", 1e-6, "mm²"),
    "square_millimeters": ("area", "m2", 1e-6, "mm²"),
    "cm2": ("area", "m2", 1e-4, "cm²"),
    "cm²": ("area", "m2", 1e-4, "cm²"),
    "sq_cm": ("area", "m2", 1e-4, "cm²"),
    "square_centimetres": ("area", "m2", 1e-4, "cm²"),
    "square_centimeters": ("area", "m2", 1e-4, "cm²"),
    "m2": ("area", "m2", 1.0, "m²"),
    "m²": ("area", "m2", 1.0, "m²"),
    "sqm": ("area", "m2", 1.0, "m²"),
    "sq_m": ("area", "m2", 1.0, "m²"),
    "square_metres": ("area", "m2", 1.0, "m²"),
    "square_meters": ("area", "m2", 1.0, "m²"),
    # Angle -> degrees (deg)
    "deg": ("angle", "deg", 1.0, "°"),
    "degree": ("angle", "deg", 1.0, "°"),
    "degrees": ("angle", "deg", 1.0, "°"),
    "°": ("angle", "deg", 1.0, "°"),
    "rad": ("angle", "deg", 180.0 / math.pi, "rad"),
    "radian": ("angle", "deg", 180.0 / math.pi, "rad"),
    "radians": ("angle", "deg", 180.0 / math.pi, "rad"),
    # Dimensionless ratio / percentage
    "ratio": ("ratio", "ratio", 1.0, ""),
    "dimensionless": ("ratio", "ratio", 1.0, ""),
    "unitless": ("ratio", "ratio", 1.0, ""),
    "%": ("ratio", "ratio", 0.01, "%"),
    "percent": ("ratio", "ratio", 0.01, "%"),
    "percentage": ("ratio", "ratio", 0.01, "%"),
}

SUPPORTED_OPERATORS = {"<", "<=", ">", ">=", "=", "==", "!=", "between", "in_range"}


def parse_unit(unit_str: str | None) -> dict[str, Any] | None:
    if not unit_str or not isinstance(unit_str, str):
        return None
    key = unit_str.strip().lower().replace(" ", "_")
    spec = _UNIT_TABLE.get(key)
    if not spec:
        return None
    family, canonical_unit, factor, symbol = spec
    return {
        "raw": unit_str.strip(),
        "family": family,
        "canonical_unit": canonical_unit,
        "factor": factor,
        "symbol": symbol,
    }


def _to_finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def convert_value(value: Any, from_unit: str | None, to_unit: str | None = None) -> dict[str, Any]:
    num = _to_finite_float(value)
    if num is None:
        return {"status": "invalid_value", "value": None, "unit": None, "error": f"Non-finite or invalid numeric value: {value!r}"}
    src = parse_unit(from_unit)
    if src is None:
        return {"status": "unsupported_unit", "value": None, "unit": None, "error": f"Unsupported source unit: {from_unit!r}"}
    canonical_val = num * src["factor"]
    if to_unit is None:
        return {
            "status": "ok",
            "raw_value": num,
            "raw_unit": src["symbol"] or src["canonical_unit"],
            "value": round(canonical_val, 6),
            "unit": src["canonical_unit"],
            "family": src["family"],
            "conversion_factor": src["factor"],
        }
    dst = parse_unit(to_unit)
    if dst is None:
        return {"status": "unsupported_unit", "value": None, "unit": None, "error": f"Unsupported target unit: {to_unit!r}"}
    if dst["family"] != src["family"]:
        return {
            "status": "incompatible_units",
            "value": None,
            "unit": None,
            "error": f"Incompatible unit dimensions: '{from_unit}' ({src['family']}) vs '{to_unit}' ({dst['family']}).",
        }
    converted = canonical_val / dst["factor"]
    return {
        "status": "ok",
        "raw_value": num,
        "raw_unit": src["symbol"] or src["canonical_unit"],
        "value": round(converted, 6),
        "unit": dst["symbol"] or dst["canonical_unit"],
        "family": src["family"],
        "conversion_factor": round(src["factor"] / dst["factor"], 9),
    }


def compare_engineering_measurements(
    observed_raw: Any,
    observed_unit: str | None,
    operator: str | None,
    expected_raw: Any,
    expected_unit: str | None,
    *,
    allow_negative: bool = False,
    rel_tol: float = 1e-4,
    abs_tol_canonical: float = 1e-3,
) -> dict[str, Any]:
    """Compare observed & expected engineering values with strict unit conversion & operator checks."""
    op = (operator or "").strip().lower()
    base_meta: dict[str, Any] = {
        "observed_raw_value": observed_raw,
        "observed_raw_unit": observed_unit,
        "operator": operator,
        "expected_raw_value": expected_raw,
        "expected_raw_unit": expected_unit,
        "normalised_observed": None,
        "normalised_expected": None,
        "canonical_unit": None,
        "conversion_factor_observed": None,
        "conversion_factor_expected": None,
        "tolerance": abs_tol_canonical,
        "satisfied": None,
    }

    if op not in SUPPORTED_OPERATORS:
        return {**base_meta, "status": "unsupported_operator", "reason": f"Unsupported comparison operator '{operator}'."}

    obs_c = convert_value(observed_raw, observed_unit)
    if obs_c["status"] != "ok":
        return {**base_meta, "status": obs_c["status"], "reason": obs_c["error"]}
    if not allow_negative and obs_c["raw_value"] < 0:
        return {**base_meta, "status": "invalid_value", "reason": f"Negative observed dimension not allowed: {obs_c['raw_value']} {obs_c['raw_unit']}."}

    if op in ("between", "in_range"):
        if not isinstance(expected_raw, (list, tuple)) or len(expected_raw) != 2:
            return {**base_meta, "status": "invalid_value", "reason": "Range operator requires a two-element [min, max] expected value."}
        lo_c = convert_value(expected_raw[0], expected_unit)
        hi_c = convert_value(expected_raw[1], expected_unit)
        if lo_c["status"] != "ok" or hi_c["status"] != "ok":
            return {**base_meta, "status": "invalid_value", "reason": "Invalid range bounds or units."}
        if lo_c["family"] != obs_c["family"] or hi_c["family"] != obs_c["family"]:
            return {**base_meta, "status": "incompatible_units", "reason": f"Incompatible dimensions: observed ({obs_c['family']}) vs expected range ({lo_c['family']})."}
        if lo_c["value"] > hi_c["value"]:
            return {**base_meta, "status": "invalid_value", "reason": "Invalid range: lower bound exceeds upper bound."}
        tol = max(abs_tol_canonical, rel_tol * max(abs(lo_c["value"]), abs(hi_c["value"])))
        satisfied = (obs_c["value"] + tol >= lo_c["value"]) and (obs_c["value"] - tol <= hi_c["value"])
        return {
            **base_meta,
            "status": "ok",
            "normalised_observed": obs_c["value"],
            "normalised_expected": [lo_c["value"], hi_c["value"]],
            "canonical_unit": obs_c["unit"],
            "conversion_factor_observed": obs_c["conversion_factor"],
            "conversion_factor_expected": lo_c["conversion_factor"],
            "tolerance": tol,
            "satisfied": satisfied,
            "formatted_comparison": f"{obs_c['raw_value']:.2f} {obs_c['raw_unit']} vs [{lo_c['raw_value']:.2f}, {hi_c['raw_value']:.2f}] {lo_c['raw_unit']}",
            "reason": "Range comparison evaluated in canonical units.",
        }

    exp_c = convert_value(expected_raw, expected_unit)
    if exp_c["status"] != "ok":
        return {**base_meta, "status": exp_c["status"], "reason": exp_c["error"]}
    if obs_c["family"] != exp_c["family"]:
        return {
            **base_meta,
            "status": "incompatible_units",
            "reason": f"Incompatible dimensions: observed {obs_c['raw_value']:.2f} {obs_c['raw_unit']} ({obs_c['family']}) cannot be compared with expected {exp_c['raw_value']:.2f} {exp_c['raw_unit']} ({exp_c['family']}).",
        }
    if not allow_negative and exp_c["raw_value"] < 0:
        return {**base_meta, "status": "invalid_value", "reason": f"Negative expected dimension not allowed: {exp_c['raw_value']} {exp_c['raw_unit']}."}

    ov = obs_c["value"]
    ev = exp_c["value"]
    tol = max(abs_tol_canonical, rel_tol * max(abs(ov), abs(ev)))

    if op == ">=":
        satisfied = ov + tol >= ev
    elif op == ">":
        satisfied = ov > ev + tol
    elif op == "<=":
        satisfied = ov <= ev + tol
    elif op == "<":
        satisfied = ov + tol < ev
    elif op in ("=", "=="):
        satisfied = abs(ov - ev) <= tol
    elif op == "!=":
        satisfied = abs(ov - ev) > tol
    else:
        return {**base_meta, "status": "unsupported_operator", "reason": f"Unsupported operator '{operator}'."}

    exp_disp = (
        f"{exp_c['raw_value']:.2f} {exp_c['raw_unit']}"
        if exp_c["raw_unit"] == obs_c["unit"]
        else f"{exp_c['raw_value']:.2f} {exp_c['raw_unit']} ({ev:.3f} {obs_c['unit']})"
    )
    obs_disp = f"{obs_c['raw_value']:.2f} {obs_c['raw_unit']}"
    return {
        **base_meta,
        "status": "ok",
        "normalised_observed": ov,
        "normalised_expected": ev,
        "canonical_unit": obs_c["unit"],
        "conversion_factor_observed": obs_c["conversion_factor"],
        "conversion_factor_expected": exp_c["conversion_factor"],
        "tolerance": tol,
        "satisfied": satisfied,
        "formatted_comparison": f"{obs_disp} {op} {exp_disp}",
        "reason": "Comparison evaluated in canonical units.",
    }
