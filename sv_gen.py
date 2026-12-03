"""SystemVerilog module and self-checking testbench generator."""

from __future__ import annotations

from typing import Dict, Sequence


def generate_sv_module(
    module_name: str,
    inputs: Sequence[str],
    outputs: Sequence[str],
    expressions: Dict[str, str],
) -> str:
    """Generate an assign-style SystemVerilog module using `logic`."""
    if not module_name.strip():
        raise ValueError("module_name cannot be empty.")

    port_lines = []
    for inp in inputs:
        port_lines.append(f"    input  logic {inp}")
    for out in outputs:
        port_lines.append(f"    output logic {out}")

    ports_block = ",\n".join(port_lines)

    assign_lines = []
    for out in outputs:
        if out not in expressions:
            raise ValueError(f"Missing expression for output '{out}'.")
        assign_lines.append(f"    assign {out} = {expressions[out]};")

    assigns_block = "\n".join(assign_lines)

    return (
        f"`timescale 1ns/1ps\n\n"
        f"module {module_name} (\n"
        f"{ports_block}\n"
        f");\n\n"
        f"{assigns_block}\n\n"
        f"endmodule\n"
    )


def generate_sv_testbench(
    module_name: str,
    inputs: Sequence[str],
    outputs: Sequence[str],
    sim_results_filename: str = "sim_results.txt",
) -> str:
    """Generate a self-checking SystemVerilog testbench that loops over all 2^N combinations
    and writes each row to sim_results_filename.
    """
    n_in = len(inputs)
    if n_in < 1:
        raise ValueError("At least 1 input is required.")

    decl_lines = [f"    logic {name};" for name in list(inputs) + list(outputs)]
    decls_block = "\n".join(decl_lines)

    conn_lines = [f"        .{name}({name})" for name in list(inputs) + list(outputs)]
    conns_block = ",\n".join(conn_lines)

    # Assign MSB-first: inputs[0] gets bit (n_in - 1), inputs[-1] gets bit 0
    assign_bits = []
    for idx, inp in enumerate(inputs):
        bit_pos = n_in - 1 - idx
        assign_bits.append(f"            {inp} = vec[{bit_pos}];")
    assign_bits_block = "\n".join(assign_bits)

    all_signals = list(inputs) + list(outputs)
    fmt_spec = ",".join(["%0b"] * len(all_signals))
    fmt_args = ", ".join(all_signals)
    header_str = ",".join(all_signals)

    return (
        f"`timescale 1ns/1ps\n\n"
        f"module tb_{module_name};\n"
        f"{decls_block}\n\n"
        f"    {module_name} dut (\n"
        f"{conns_block}\n"
        f"    );\n\n"
        f"    integer fd;\n"
        f"    logic [{n_in - 1}:0] vec;\n\n"
        f"    initial begin\n"
        f"        fd = $fopen(\"{sim_results_filename}\", \"w\");\n"
        f"        if (fd == 0) begin\n"
        f"            $display(\"ERROR: Could not open {sim_results_filename}\");\n"
        f"            $finish;\n"
        f"        end\n"
        f"        $fwrite(fd, \"{header_str}\\n\");\n\n"
        f"        for (int i = 0; i < (1 << {n_in}); i++) begin\n"
        f"            vec = i[{n_in - 1}:0];\n"
        f"{assign_bits_block}\n"
        f"            #1;\n"
        f"            if (^({{{', '.join(outputs)}}}) === 1'bx) begin\n"
        f"                $display(\"ERROR: Unknown X output at i=%0d\", i);\n"
        f"            end\n"
        f"            $fwrite(fd, \"{fmt_spec}\\n\", {fmt_args});\n"
        f"        end\n\n"
        f"        $fclose(fd);\n"
        f"        $display(\"SIMULATION_COMPLETE\");\n"
        f"        $finish;\n"
        f"    end\n"
        f"endmodule\n"
    )

