# Boolean Generator & Vivado Verification Dashboard

Desktop dashboard in Python (CustomTkinter with Tkinter fallback) for:
1. Loading/editing CSV truth tables (up to 8 inputs, supporting don't-cares `x`).
2. Minimizing Boolean expressions with SymPy (`SOPform` / `POSform`) and running a full-table self-check.
3. Generating `assign`-style SystemVerilog (`logic`) modules and self-checking testbenches.
4. Running Vivado (`xvlog -sv`, `xelab`, `xsim -runall`) in the background, comparing `sim_results.txt` row-by-row, and computing `ER`, `MED`, and `MRED` from simulated outputs.

## Setup & Run

```bash
pip install -r requirements.txt
python app.py
```

## Run Tests

```bash
python -m pytest -v
```

