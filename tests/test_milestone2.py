"""Unit tests for Milestone 2: vivado_runner.py."""

import os
import tempfile

from minimize import parse_csv_truth_table
from vivado_runner import parse_sim_results, run_vivado_simulation


def test_parse_sim_results_pass_and_fail():
    csv_text = "\n".join(
        [
            "a,b,y",
            "0,0,0",
            "0,1,x",
            "1,0,1",
            "1,1,0",
        ]
    )
    tt = parse_csv_truth_table(csv_text)

    with tempfile.TemporaryDirectory() as tmp:
        sim_file = os.path.join(tmp, "sim_results.txt")
        with open(sim_file, "w", encoding="utf-8") as f:
            f.write("a,b,y\n0,0,0\n0,1,1\n1,0,1\n1,1,0\n")

        sim_outs, comps, all_passed = parse_sim_results(sim_file, tt)
        assert all_passed is True
        assert len(sim_outs) == 4
        assert all(c.passed for c in comps)

        # Now write a mismatching row (1,1 -> 1 instead of 0)
        with open(sim_file, "w", encoding="utf-8") as f:
            f.write("a,b,y\n0,0,0\n0,1,1\n1,0,1\n1,1,1\n")

        _, comps2, all_passed2 = parse_sim_results(sim_file, tt)
        assert all_passed2 is False
        assert comps2[3].passed is False


def test_vivado_missing_reports_clear_error():
    tt = parse_csv_truth_table("a,b,y\n0,0,0\n0,1,1\n1,0,1\n1,1,0\n")
    res = run_vivado_simulation(
        sv_module_code="module m(input logic a, b, output logic y); assign y = a ^ b; endmodule\n",
        sv_tb_code="module tb_m; endmodule\n",
        module_name="m",
        tt=tt,
        vivado_bin="C:\\nonexistent_vivado_path_12345\\bin",
    )
    assert res.success is False
    assert res.error_message is not None
    assert "xvlog" in res.error_message
    assert "ERROR:" in res.raw_log

