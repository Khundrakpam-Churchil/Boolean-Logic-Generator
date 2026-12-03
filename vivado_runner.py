"""Vivado xsim runner: xvlog -> xelab -> xsim, plus sim_results.txt parsing & comparison."""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from minimize import TruthTable


@dataclass
class RowComparison:
    """Comparison between expected truth table row and simulated output row."""

    row_idx: int
    inputs: Dict[str, int]
    expected: Dict[str, str]
    simulated: Dict[str, int]
    passed: bool


@dataclass
class VivadoResult:
    """Result of running xvlog, xelab, and xsim."""

    success: bool
    raw_log: str
    error_message: Optional[str] = None
    sim_outputs: List[Dict[str, int]] = field(default_factory=list)
    comparisons: List[RowComparison] = field(default_factory=list)
    all_rows_passed: bool = False


def _resolve_tool(vivado_bin: str, tool_name: str) -> str:
    """Resolve Vivado executable (.bat on Windows if present)."""
    if vivado_bin:
        candidates = [
            os.path.join(vivado_bin, f"{tool_name}.bat"),
            os.path.join(vivado_bin, f"{tool_name}.exe"),
            os.path.join(vivado_bin, tool_name),
        ]
        for cand in candidates:
            if os.path.isfile(cand):
                return cand
        raise FileNotFoundError(
            f"Could not find '{tool_name}' (.bat/.exe) in Vivado bin path: {vivado_bin!r}"
        )

    found = shutil.which(f"{tool_name}.bat") or shutil.which(tool_name)
    if not found:
        raise FileNotFoundError(
            f"Could not find '{tool_name}' on PATH and no Vivado bin path was configured."
        )
    return found


def parse_sim_results(
    sim_results_path: str,
    tt: TruthTable,
) -> tuple[List[Dict[str, int]], List[RowComparison], bool]:
    """Parse sim_results.txt and compare against the truth table row by row."""
    if not os.path.isfile(sim_results_path):
        raise FileNotFoundError(f"Simulation output file not found: {sim_results_path}")

    with open(sim_results_path, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]

    if len(lines) < 2:
        raise ValueError(f"sim_results.txt has insufficient rows ({len(lines)}).")

    reader = csv.reader(lines)
    all_rows = list(reader)
    headers = [h.strip() for h in all_rows[0]]
    expected_headers = list(tt.inputs) + list(tt.outputs)
    if headers != expected_headers:
        raise ValueError(
            f"sim_results.txt header {headers} does not match expected {expected_headers}."
        )

    sim_by_input: Dict[tuple[int, ...], Dict[str, int]] = {}
    for row_num, row in enumerate(all_rows[1:], start=1):
        if len(row) != len(headers):
            raise ValueError(
                f"sim_results.txt row {row_num} has {len(row)} columns, expected {len(headers)}."
            )
        in_key = tuple(int(v.strip()) for v in row[: len(tt.inputs)])
        out_dict = {
            out_name: int(val.strip())
            for out_name, val in zip(tt.outputs, row[len(tt.inputs) :])
        }
        sim_by_input[in_key] = out_dict

    sim_outputs: List[Dict[str, int]] = []
    comparisons: List[RowComparison] = []
    all_passed = True

    for row_idx, in_row in enumerate(tt.input_rows):
        in_key = tuple(in_row)
        if in_key not in sim_by_input:
            raise ValueError(
                f"Truth table input combination {dict(zip(tt.inputs, in_row))} "
                f"was not found in sim_results.txt."
            )
        sim_out = sim_by_input[in_key]
        exp_out = dict(zip(tt.outputs, tt.output_rows[row_idx]))

        row_passed = True
        for out_name in tt.outputs:
            if exp_out[out_name] == "x":
                continue
            if sim_out[out_name] != int(exp_out[out_name]):
                row_passed = False
                break

        if not row_passed:
            all_passed = False

        sim_outputs.append(sim_out)
        comparisons.append(
            RowComparison(
                row_idx=row_idx,
                inputs=dict(zip(tt.inputs, in_row)),
                expected=exp_out,
                simulated=sim_out,
                passed=row_passed,
            )
        )

    return sim_outputs, comparisons, all_passed


def run_vivado_simulation(
    sv_module_code: str,
    sv_tb_code: str,
    module_name: str,
    tt: TruthTable,
    vivado_bin: str = "",
    work_dir: Optional[str] = None,
) -> VivadoResult:
    """Run xvlog -sv, xelab, and xsim -runall in a temp folder and compare results."""
    logs: List[str] = []
    temp_ctx = None
    if work_dir:
        os.makedirs(work_dir, exist_ok=True)
        run_dir = tempfile.mkdtemp(prefix="vivado_sim_", dir=work_dir)
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="vivado_sim_")
        run_dir = temp_ctx.name

    try:
        xvlog = _resolve_tool(vivado_bin, "xvlog")
        xelab = _resolve_tool(vivado_bin, "xelab")
        xsim = _resolve_tool(vivado_bin, "xsim")

        dut_path = os.path.join(run_dir, f"{module_name}.sv")
        tb_path = os.path.join(run_dir, f"tb_{module_name}.sv")
        with open(dut_path, "w", encoding="utf-8") as f:
            f.write(sv_module_code)
        with open(tb_path, "w", encoding="utf-8") as f:
            f.write(sv_tb_code)

        steps = [
            ("xvlog", [xvlog, "-sv", dut_path, tb_path]),
            ("xelab", [xelab, f"tb_{module_name}", "-debug", "typical", "-s", f"sim_{module_name}"]),
            ("xsim", [xsim, f"sim_{module_name}", "-runall"]),
        ]

        for step_name, cmd in steps:
            logs.append(f"=== {step_name}: {' '.join(cmd)} ===")
            proc = subprocess.run(
                cmd,
                cwd=run_dir,
                capture_output=True,
                text=True,
                shell=False,
            )
            if proc.stdout:
                logs.append(proc.stdout.rstrip())
            if proc.stderr:
                logs.append(proc.stderr.rstrip())
            if proc.returncode != 0:
                err_msg = f"{step_name} failed with exit code {proc.returncode}."
                logs.append(f"ERROR: {err_msg}")
                return VivadoResult(
                    success=False,
                    raw_log="\n".join(logs),
                    error_message=err_msg,
                )

        sim_results_path = os.path.join(run_dir, "sim_results.txt")
        sim_outputs, comparisons, all_passed = parse_sim_results(sim_results_path, tt)
        return VivadoResult(
            success=True,
            raw_log="\n".join(logs),
            sim_outputs=sim_outputs,
            comparisons=comparisons,
            all_rows_passed=all_passed,
        )

    except Exception as exc:
        logs.append(f"ERROR: {exc}")
        return VivadoResult(
            success=False,
            raw_log="\n".join(logs),
            error_message=str(exc),
        )
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


def run_vivado_simulation_async(
    sv_module_code: str,
    sv_tb_code: str,
    module_name: str,
    tt: TruthTable,
    vivado_bin: str,
    work_dir: Optional[str],
    on_complete: Callable[[VivadoResult], None],
) -> threading.Thread:
    """Run Vivado simulation in a background thread and invoke on_complete(result)."""
    def _worker() -> None:
        res = run_vivado_simulation(
            sv_module_code=sv_module_code,
            sv_tb_code=sv_tb_code,
            module_name=module_name,
            tt=tt,
            vivado_bin=vivado_bin,
            work_dir=work_dir,
        )
        on_complete(res)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    return thread

