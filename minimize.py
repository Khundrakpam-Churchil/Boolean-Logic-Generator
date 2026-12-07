"""Boolean minimization and Verilog expression conversion/verification."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from sympy import Symbol
from sympy.logic.boolalg import And, BooleanFalse, BooleanTrue, Not, Or, POSform, SOPform


@dataclass
class TruthTable:
    """Parsed truth table with input/output column names and row values."""

    inputs: List[str]
    outputs: List[str]
    input_rows: List[List[int]]
    output_rows: List[List[str]]  # each entry is '0', '1', or 'x'

    def row_env(self, row_idx: int) -> Dict[str, int]:
        """Return input name -> 0/1 mapping for a given row."""
        return dict(zip(self.inputs, self.input_rows[row_idx]))


def _infer_num_inputs(num_cols: int, num_rows: int) -> int:
    """Infer the number of input columns from row count when num_inputs is omitted."""
    if num_rows > 0 and (num_rows & (num_rows - 1)) == 0:
        k = num_rows.bit_length() - 1
        if 1 <= k < num_cols:
            return k
    raise ValueError(
        f"Cannot infer number of input columns from {num_rows} rows and {num_cols} columns. "
        "Provide a complete 2^N truth table or specify num_inputs explicitly."
    )


def parse_csv_truth_table(csv_text: str, num_inputs: Optional[int] = None) -> TruthTable:
    """Parse a CSV truth table (input columns first, then output columns).

    Supports don't-cares marked as 'x' or 'X' in output columns.
    """
    lines = [line.strip() for line in csv_text.splitlines() if line.strip()]
    if not lines:
        raise ValueError("Truth table CSV is empty.")

    reader = csv.reader(io.StringIO("\n".join(lines)))
    all_rows = [[cell.strip() for cell in row] for row in reader if any(c.strip() for c in row)]
    if len(all_rows) < 2:
        raise ValueError("Truth table CSV must contain a header row and at least one data row.")

    headers = all_rows[0]
    data_rows = all_rows[1:]
    num_cols = len(headers)
    if num_cols < 2:
        raise ValueError("Truth table must have at least 1 input column and 1 output column.")

    if len(set(headers)) != len(headers):
        raise ValueError(f"Duplicate column names found in header: {headers}")

    if num_inputs is None:
        num_inputs = _infer_num_inputs(num_cols, len(data_rows))

    if not (1 <= num_inputs < num_cols):
        raise ValueError(
            f"num_inputs ({num_inputs}) must be between 1 and {num_cols - 1}."
        )
    if num_inputs > 8:
        raise ValueError(f"Up to 8 inputs are supported (got {num_inputs}).")

    inputs = headers[:num_inputs]
    outputs = headers[num_inputs:]

    input_rows: List[List[int]] = []
    output_rows: List[List[str]] = []

    for idx, row in enumerate(data_rows, start=1):
        if len(row) != num_cols:
            raise ValueError(
                f"Row {idx} has {len(row)} columns, expected {num_cols}."
            )
        in_vals: List[int] = []
        for c_idx, val in enumerate(row[:num_inputs]):
            if val not in ("0", "1"):
                raise ValueError(
                    f"Invalid input value '{val}' at row {idx}, column '{inputs[c_idx]}'. Expected '0' or '1'."
                )
            in_vals.append(int(val))

        out_vals: List[str] = []
        for c_idx, val in enumerate(row[num_inputs:]):
            norm = val.lower()
            if norm not in ("0", "1", "x"):
                raise ValueError(
                    f"Invalid output value '{val}' at row {idx}, column '{outputs[c_idx]}'. Expected '0', '1', or 'x'."
                )
            out_vals.append(norm)

        input_rows.append(in_vals)
        output_rows.append(out_vals)

    return TruthTable(
        inputs=inputs,
        outputs=outputs,
        input_rows=input_rows,
        output_rows=output_rows,
    )


def _cell_to_str(val) -> str:
    """Normalize an Excel cell value to a clean string ('0', '1', 'x', or header)."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, (int, float)):
        if float(val).is_integer():
            return str(int(val))
    return str(val).strip()


def parse_excel_truth_table(xlsx_path: str, num_inputs: Optional[int] = None) -> TruthTable:
    """Parse an Excel (.xlsx/.xlsm) truth table.

    Supports both plain truth tables (input columns first, then output columns)
    and annotated compressor sheets containing 'x4..x0' and 'Approx sum_a/c1_a/c2_a'.
    """
    try:
        import openpyxl
    except ImportError as exc:
        raise ImportError("openpyxl is required to load Excel files. Run: pip install openpyxl") from exc

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    ws = wb.active

    # 1. Check for annotated compressor format (e.g. Set E / Set U / Set F sheets)
    annotated_cols = ["x4", "x3", "x2", "x1", "x0", "Approx sum_a", "Approx c1_a", "Approx c2_a"]
    for r in range(1, ws.max_row + 1):
        row_vals = [_cell_to_str(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
        if all(col in row_vals for col in annotated_cols):
            col_indices = [row_vals.index(col) + 1 for col in annotated_cols]
            lines = ["x4,x3,x2,x1,x0,sum_a,c1_a,c2_a"]
            for dr in range(r + 1, ws.max_row + 1):
                vals = [_cell_to_str(ws.cell(dr, ci).value) for ci in col_indices]
                if not any(vals):
                    continue
                if any(v.lower() not in ("0", "1", "x") for v in vals):
                    break
                lines.append(",".join(vals))
            if len(lines) > 1:
                return parse_csv_truth_table("\n".join(lines), num_inputs=5)

    # 2. Fallback: plain truth table (first non-empty row = headers, subsequent non-empty rows = data)
    raw_rows: List[List[str]] = []
    for r in range(1, ws.max_row + 1):
        row_vals = [_cell_to_str(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
        if any(row_vals):
            raw_rows.append(row_vals)

    if len(raw_rows) < 2:
        raise ValueError(f"Excel file '{xlsx_path}' does not contain a valid truth table.")

    # Trim trailing empty columns based on header row
    headers = raw_rows[0]
    while headers and headers[-1] == "":
        headers.pop()
    num_cols = len(headers)

    csv_lines = [",".join(headers)]
    for row in raw_rows[1:]:
        trimmed = row[:num_cols]
        if any(trimmed):
            csv_lines.append(",".join(trimmed))

    return parse_csv_truth_table("\n".join(csv_lines), num_inputs=num_inputs)


def sympy_to_verilog(expr) -> str:
    """Convert a SymPy boolean expression into a Verilog expression (~, &, |)."""
    if expr is BooleanTrue or expr == True:  # noqa: E712
        return "1'b1"
    if expr is BooleanFalse or expr == False:  # noqa: E712
        return "1'b0"
    if isinstance(expr, Symbol):
        return str(expr)
    if isinstance(expr, Not):
        arg = expr.args[0]
        inner = sympy_to_verilog(arg)
        if isinstance(arg, (And, Or)):
            return f"~({inner})"
        return f"~{inner}"
    if isinstance(expr, And):
        parts = []
        for arg in expr.args:
            s = sympy_to_verilog(arg)
            if isinstance(arg, Or):
                s = f"({s})"
            parts.append(s)
        return " & ".join(parts)
    if isinstance(expr, Or):
        parts = []
        for arg in expr.args:
            s = sympy_to_verilog(arg)
            if isinstance(arg, And):
                s = f"({s})"
            parts.append(s)
        return " | ".join(parts)
    raise TypeError(f"Unsupported SymPy expression node: {type(expr).__name__} ({expr})")


def minimize_output(
    inputs: Sequence[str],
    input_rows: Sequence[Sequence[int]],
    output_col: Sequence[str],
    form: str = "SOP",
) -> str:
    """Minimize a single output column using SymPy SOPform or POSform."""
    form_upper = form.upper()
    if form_upper not in ("SOP", "POS"):
        raise ValueError(f"Unsupported minimization form '{form}'. Expected 'SOP' or 'POS'.")

    minterms: List[List[int]] = []
    dontcares: List[List[int]] = []
    for in_row, out_val in zip(input_rows, output_col):
        if out_val == "1":
            minterms.append(list(in_row))
        elif out_val == "x":
            dontcares.append(list(in_row))

    if not minterms:
        return "1'b0"
    if len(minterms) + len(dontcares) == len(input_rows):
        return "1'b1"

    symbols = [Symbol(name) for name in inputs]
    if form_upper == "SOP":
        expr = SOPform(symbols, minterms, dontcares)
    else:
        expr = POSform(symbols, minterms, dontcares)

    return sympy_to_verilog(expr)


def minimize_truth_table(tt: TruthTable, form: str = "SOP") -> Dict[str, str]:
    """Minimize all output columns of a TruthTable."""
    expressions: Dict[str, str] = {}
    for col_idx, out_name in enumerate(tt.outputs):
        col_vals = [row[col_idx] for row in tt.output_rows]
        expressions[out_name] = minimize_output(tt.inputs, tt.input_rows, col_vals, form=form)
    return expressions


_TOKEN_RE = re.compile(r"\s*(1'b0|1'b1|[A-Za-z_][A-Za-z0-9_]*|[~&|^()])")


def evaluate_verilog_expr(expr: str, env: Dict[str, int]) -> int:
    """Evaluate a Verilog boolean expression (~, &, |, ^, 1'b0, 1'b1) for an input env."""
    tokens: List[str] = []
    pos = 0
    while pos < len(expr):
        m = _TOKEN_RE.match(expr, pos)
        if not m:
            if expr[pos:].strip() == "":
                break
            raise ValueError(f"Unexpected character in expression at pos {pos}: {expr[pos:]!r}")
        tokens.append(m.group(1))
        pos = m.end()

    idx = 0

    def peek() -> Optional[str]:
        return tokens[idx] if idx < len(tokens) else None

    def consume() -> str:
        nonlocal idx
        tok = tokens[idx]
        idx += 1
        return tok

    def parse_or() -> int:
        val = parse_xor()
        while peek() == "|":
            consume()
            val = val | parse_xor()
        return val

    def parse_xor() -> int:
        val = parse_and()
        while peek() == "^":
            consume()
            val = val ^ parse_and()
        return val

    def parse_and() -> int:
        val = parse_unary()
        while peek() == "&":
            consume()
            val = val & parse_unary()
        return val

    def parse_unary() -> int:
        if peek() == "~":
            consume()
            return 1 - parse_unary()
        return parse_primary()

    def parse_primary() -> int:
        tok = peek()
        if tok is None:
            raise ValueError(f"Unexpected end of expression: {expr!r}")
        if tok == "(":
            consume()
            val = parse_or()
            if peek() != ")":
                raise ValueError(f"Missing closing ')' in expression: {expr!r}")
            consume()
            return val
        consume()
        if tok == "1'b0":
            return 0
        if tok == "1'b1":
            return 1
        if tok not in env:
            raise KeyError(f"Unknown signal '{tok}' in expression: {expr!r}")
        return int(env[tok]) & 1

    result = parse_or()
    if idx != len(tokens):
        raise ValueError(f"Unexpected trailing token '{tokens[idx]}' in expression: {expr!r}")
    return result


def self_check(tt: TruthTable, expressions: Dict[str, str]) -> None:
    """Evaluate every expression over all rows of tt; raise ValueError on any mismatch."""
    for out_idx, out_name in enumerate(tt.outputs):
        if out_name not in expressions:
            raise ValueError(f"Missing expression for output '{out_name}'.")
        expr = expressions[out_name]
        for row_idx in range(len(tt.input_rows)):
            expected = tt.output_rows[row_idx][out_idx]
            if expected == "x":
                continue
            env = tt.row_env(row_idx)
            actual = evaluate_verilog_expr(expr, env)
            if actual != int(expected):
                raise ValueError(
                    f"Self-check failed for output '{out_name}' at row {row_idx} "
                    f"(inputs={env}): expected {expected}, got {actual} (expr={expr})."
                )


def generate_truth_table_from_expressions(
    inputs: Sequence[str],
    expr_text: str,
) -> tuple[TruthTable, Dict[str, str]]:
    """Generate a complete 2^N TruthTable from `out = expr` lines."""
    clean_inputs = [inp.strip() for inp in inputs if inp.strip()]
    if not (1 <= len(clean_inputs) <= 8):
        raise ValueError(f"Number of inputs must be between 1 and 8 (got {len(clean_inputs)}).")
    if len(set(clean_inputs)) != len(clean_inputs):
        raise ValueError(f"Duplicate input names: {clean_inputs}")

    outputs: List[str] = []
    expressions: Dict[str, str] = {}
    for line_no, raw_line in enumerate(expr_text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        if "=" not in line:
            raise ValueError(f"Line {line_no} must be in 'output = expression' format: {line!r}")
        out_name, expr = line.split("=", 1)
        out_name = out_name.strip()
        expr = expr.strip().rstrip(";")
        if not out_name or not expr:
            raise ValueError(f"Invalid assignment on line {line_no}: {line!r}")
        if out_name in expressions:
            raise ValueError(f"Duplicate output '{out_name}' on line {line_no}.")
        outputs.append(out_name)
        expressions[out_name] = expr

    if not outputs:
        raise ValueError("No output expressions provided.")

    n_in = len(clean_inputs)
    input_rows: List[List[int]] = []
    output_rows: List[List[str]] = []

    for i in range(1 << n_in):
        in_row = [(i >> (n_in - 1 - b)) & 1 for b in range(n_in)]
        env = dict(zip(clean_inputs, in_row))
        out_row = [str(evaluate_verilog_expr(expressions[out], env)) for out in outputs]
        input_rows.append(in_row)
        output_rows.append(out_row)

    tt = TruthTable(
        inputs=clean_inputs,
        outputs=outputs,
        input_rows=input_rows,
        output_rows=output_rows,
    )
    return tt, expressions

