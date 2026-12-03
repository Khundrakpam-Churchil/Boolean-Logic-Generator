"""Error metrics calculation: ED, ER, MED, MRED."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from minimize import TruthTable


@dataclass
class RowMetric:
    """Per-row error metrics."""

    row_idx: int
    exact: float
    approx: float
    ed: float
    red: Optional[float]  # None when exact == 0


@dataclass
class MetricsResult:
    """Aggregate and per-row error metrics."""

    er: float
    med: float
    mred: float
    total_rows: int
    error_count: int
    mred_skipped_zero_exact: int
    per_row: List[RowMetric]


def compute_metrics(
    tt: TruthTable,
    input_weights: Dict[str, float],
    output_weights: Dict[str, float],
    sim_outputs: Optional[Sequence[Dict[str, int]]] = None,
) -> MetricsResult:
    """Compute ER, MED, and MRED over all rows of tt.

    If sim_outputs is provided, uses simulated output values; otherwise uses tt.output_rows.
    Rows where exact == 0 are skipped in MRED calculation.
    """
    for inp in tt.inputs:
        if inp not in input_weights:
            raise KeyError(f"Missing weight for input '{inp}'.")
    for out in tt.outputs:
        if out not in output_weights:
            raise KeyError(f"Missing weight for output '{out}'.")

    total_rows = len(tt.input_rows)
    if total_rows == 0:
        raise ValueError("Cannot compute metrics on an empty truth table.")

    if sim_outputs is not None and len(sim_outputs) != total_rows:
        raise ValueError(
            f"sim_outputs length ({len(sim_outputs)}) does not match truth table rows ({total_rows})."
        )

    per_row: List[RowMetric] = []
    error_count = 0
    ed_sum = 0.0
    red_sum = 0.0
    red_count = 0
    skipped_zero = 0

    for row_idx in range(total_rows):
        in_row = tt.input_rows[row_idx]
        exact = sum(input_weights[col] * val for col, val in zip(tt.inputs, in_row))

        if sim_outputs is not None:
            out_dict = sim_outputs[row_idx]
            approx = sum(output_weights[col] * int(out_dict[col]) for col in tt.outputs)
        else:
            out_row = tt.output_rows[row_idx]
            approx = 0.0
            for col, val in zip(tt.outputs, out_row):
                if val == "x":
                    raise ValueError(
                        f"Cannot compute metrics on truth table with don't-care 'x' at row {row_idx}, "
                        f"column '{col}' without simulated outputs."
                    )
                approx += output_weights[col] * int(val)

        ed = abs(exact - approx)
        if ed != 0:
            error_count += 1
        ed_sum += ed

        if exact == 0:
            red: Optional[float] = None
            skipped_zero += 1
        else:
            red = ed / exact
            red_sum += red
            red_count += 1

        per_row.append(
            RowMetric(
                row_idx=row_idx,
                exact=exact,
                approx=approx,
                ed=ed,
                red=red,
            )
        )

    er = error_count / total_rows
    med = ed_sum / total_rows
    mred = (red_sum / red_count) if red_count > 0 else 0.0

    return MetricsResult(
        er=er,
        med=med,
        mred=mred,
        total_rows=total_rows,
        error_count=error_count,
        mred_skipped_zero_exact=skipped_zero,
        per_row=per_row,
    )

