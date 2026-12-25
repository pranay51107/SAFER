from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TypedDict


class ErrorMetrics(TypedDict):
    count: int
    mae: float | None
    rmse: float | None


def calculate_error_metrics(
    estimates: Sequence[float | None],
    references: Sequence[float | None],
) -> ErrorMetrics:
    if len(estimates) != len(references):
        raise ValueError("Estimates and references must have equal lengths")

    errors = [
        abs(float(estimate) - float(reference))
        for estimate, reference in zip(estimates, references)
        if estimate is not None
        and reference is not None
        and math.isfinite(float(estimate))
        and math.isfinite(float(reference))
    ]
    if not errors:
        return {"count": 0, "mae": None, "rmse": None}

    return {
        "count": len(errors),
        "mae": sum(errors) / len(errors),
        "rmse": math.sqrt(sum(error * error for error in errors) / len(errors)),
    }
