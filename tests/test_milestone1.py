"""Unit tests for Milestone 1: minimize.py, sv_gen.py, metrics.py."""

import pytest

from metrics import compute_metrics
from minimize import (
    evaluate_verilog_expr,
    generate_truth_table_from_expressions,
    minimize_truth_table,
    parse_csv_truth_table,
    parse_excel_truth_table,
    self_check,
)
from sv_gen import generate_sv_module, generate_sv_testbench


def _make_exact_5_3_csv() -> str:
    lines = ["x5,x4,x3,x2,x1,sum,carry,cout"]
    for i in range(32):
        bits = [(i >> (4 - b)) & 1 for b in range(5)]
        ones = sum(bits)
        s = ones & 1
        c = (ones >> 1) & 1
        co = (ones >> 2) & 1
        lines.append(",".join(str(v) for v in bits + [s, c, co]))
    return "\n".join(lines)


def test_exact_5_3_compressor_sop_pos_and_metrics():
    csv_text = _make_exact_5_3_csv()
    tt = parse_csv_truth_table(csv_text)
    assert tt.inputs == ["x5", "x4", "x3", "x2", "x1"]
    assert tt.outputs == ["sum", "carry", "cout"]
    assert len(tt.input_rows) == 32

    for form in ("SOP", "POS"):
        exprs = minimize_truth_table(tt, form=form)
        self_check(tt, exprs)

    in_w = {k: 1.0 for k in tt.inputs}
    out_w = {"sum": 1.0, "carry": 2.0, "cout": 4.0}
    res = compute_metrics(tt, in_w, out_w)
    assert res.er == 0.0
    assert res.med == 0.0
    assert res.mred == 0.0
    assert res.error_count == 0
    assert res.mred_skipped_zero_exact == 1  # row 00000 has exact=0


def test_hand_verified_approximate_table():
    # 2-input approximate compressor: a,b (weight 1 each) -> s (weight 1), c (weight 2)
    # Row 0 (0,0): exact=0, approx=0*1+0*2=0 -> ED=0 (skipped in MRED)
    # Row 1 (0,1): exact=1, approx=1*1+0*2=1 -> ED=0, RED=0/1=0
    # Row 2 (1,0): exact=1, approx=1*1+0*2=1 -> ED=0, RED=0/1=0
    # Row 3 (1,1): exact=2, approx=1*1+0*2=1 -> ED=1, RED=1/2=0.5  (approximate!)
    # Expected: ER = 1/4 = 0.25, MED = 1/4 = 0.25, MRED = (0 + 0 + 0.5) / 3 = 1/6
    csv_text = "\n".join(
        [
            "a,b,s,c",
            "0,0,0,0",
            "0,1,1,0",
            "1,0,1,0",
            "1,1,1,0",
        ]
    )
    tt = parse_csv_truth_table(csv_text)
    exprs = minimize_truth_table(tt, form="SOP")
    self_check(tt, exprs)

    res = compute_metrics(tt, {"a": 1.0, "b": 1.0}, {"s": 1.0, "c": 2.0})
    assert res.er == pytest.approx(0.25)
    assert res.med == pytest.approx(0.25)
    assert res.mred == pytest.approx(1.0 / 6.0)
    assert res.mred_skipped_zero_exact == 1


def test_dont_care_and_self_check_failure():
    csv_text = "\n".join(
        [
            "a,b,y",
            "0,0,0",
            "0,1,x",
            "1,0,1",
            "1,1,1",
        ]
    )
    tt = parse_csv_truth_table(csv_text)
    exprs = minimize_truth_table(tt, form="SOP")
    self_check(tt, exprs)

    # Deliberately break expression -> must fail loudly
    with pytest.raises(ValueError, match="Self-check failed"):
        self_check(tt, {"y": "1'b0"})


def test_sv_generation_structure():
    csv_text = "\n".join(
        [
            "a,b,y",
            "0,0,0",
            "0,1,1",
            "1,0,1",
            "1,1,0",
        ]
    )
    tt = parse_csv_truth_table(csv_text)
    exprs = minimize_truth_table(tt, form="SOP")
    sv = generate_sv_module("xor2", tt.inputs, tt.outputs, exprs)
    assert "module xor2 (" in sv
    assert "input  logic a" in sv
    assert "output logic y" in sv
    assert "assign y =" in sv
    assert "endmodule" in sv

    tb = generate_sv_testbench("xor2", tt.inputs, tt.outputs)
    assert "module tb_xor2;" in tb
    assert "sim_results.txt" in tb
    assert "for (int i = 0; i < (1 << 2); i++)" in tb
    assert evaluate_verilog_expr(exprs["y"], {"a": 1, "b": 0}) == 1


def test_user_approx_5_3_example_csv():
    with open("examples/approx_5_3_compressor.csv", "r", encoding="utf-8") as f:
        tt = parse_csv_truth_table(f.read())
    assert tt.inputs == ["x4", "x3", "x2", "x1", "x0"]
    assert tt.outputs == ["sum_a", "c1_a", "c2_a"]
    exprs = minimize_truth_table(tt, form="SOP")
    self_check(tt, exprs)

    res = compute_metrics(
        tt,
        {k: 1.0 for k in tt.inputs},
        {"sum_a": 1.0, "c1_a": 2.0, "c2_a": 4.0},
    )
    assert res.error_count == 8
    assert res.er == pytest.approx(0.25)
    assert res.med == pytest.approx(0.5)


def test_boolean_to_truth_table_round_trip():
    tt, exprs = generate_truth_table_from_expressions(
        ["a", "b"],
        "sum = a ^ b\ncarry = a & b\n",
    )
    assert tt.inputs == ["a", "b"]
    assert tt.outputs == ["sum", "carry"]
    assert tt.input_rows == [[0, 0], [0, 1], [1, 0], [1, 1]]
    assert tt.output_rows == [["0", "0"], ["1", "0"], ["1", "0"], ["0", "1"]]
    self_check(tt, exprs)

    minimized = minimize_truth_table(tt, form="SOP")
    self_check(tt, minimized)


def test_parse_excel_truth_table(tmp_path):
    import openpyxl

    # Plain Excel truth table
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["a", "b", "y"])
    ws.append([0, 0, 0])
    ws.append([0, 1, 1])
    ws.append([1, 0, 1])
    ws.append([1, 1, 0])
    plain_path = tmp_path / "plain.xlsx"
    wb.save(plain_path)

    tt = parse_excel_truth_table(str(plain_path))
    assert tt.inputs == ["a", "b"]
    assert tt.outputs == ["y"]
    assert tt.output_rows == [["0"], ["1"], ["1"], ["0"]]
    exprs = minimize_truth_table(tt)
    self_check(tt, exprs)


