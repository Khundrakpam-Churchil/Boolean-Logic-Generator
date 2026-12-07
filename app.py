"""Desktop dashboard for Truth Table -> Boolean -> SystemVerilog & Vivado verification."""

from __future__ import annotations

import json
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional

try:
    import customtkinter as ctk

    ctk.set_appearance_mode("System")
    ctk.set_default_color_theme("blue")
    HAS_CTK = True
except ImportError:
    ctk = None
    HAS_CTK = False

from metrics import compute_metrics
from minimize import (
    TruthTable,
    generate_truth_table_from_expressions,
    minimize_truth_table,
    parse_csv_truth_table,
    parse_excel_truth_table,
    self_check,
)
from sv_gen import generate_sv_module, generate_sv_testbench
from vivado_runner import VivadoResult, run_vivado_simulation_async

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def _default_5_3_csv() -> str:
    lines = ["x5,x4,x3,x2,x1,sum,carry,cout"]
    for i in range(32):
        bits = [(i >> (4 - b)) & 1 for b in range(5)]
        ones = sum(bits)
        lines.append(",".join(str(v) for v in bits + [ones & 1, (ones >> 1) & 1, (ones >> 2) & 1]))
    return "\n".join(lines)


def load_config() -> dict:
    default_cfg = {
        "vivado_bin": "",
        "work_dir": "",
        "input_weights": {"x5": 1.0, "x4": 1.0, "x3": 1.0, "x2": 1.0, "x1": 1.0},
        "output_weights": {"sum": 1.0, "carry": 2.0, "cout": 4.0},
    }
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            default_cfg.update(loaded)
        except Exception:
            pass
    return default_cfg


def save_config(cfg: dict) -> None:
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


class SettingsDialog(tk.Toplevel):
    """Settings dialog for Vivado bin path, working folder, and input/output weights."""

    def __init__(self, parent: tk.Tk, cfg: dict, tt: Optional[TruthTable], on_save):
        super().__init__(parent)
        self.title("Settings")
        self.geometry("560x520")
        self.cfg = cfg
        self.tt = tt
        self.on_save = on_save
        self.transient(parent)
        self.grab_set()

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)

        # Vivado bin path
        ttk.Label(frame, text="Vivado bin path (e.g. C:\\Xilinx\\Vivado\\2023.2\\bin):").pack(anchor=tk.W)
        v_row = ttk.Frame(frame)
        v_row.pack(fill=tk.X, pady=(2, 8))
        self.vivado_var = tk.StringVar(value=cfg.get("vivado_bin", ""))
        ttk.Entry(v_row, textvariable=self.vivado_var).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(v_row, text="Browse...", command=self._browse_vivado).pack(side=tk.LEFT, padx=(6, 0))

        # Working folder
        ttk.Label(frame, text="Working folder (optional, blank = system temp):").pack(anchor=tk.W)
        w_row = ttk.Frame(frame)
        w_row.pack(fill=tk.X, pady=(2, 10))
        self.workdir_var = tk.StringVar(value=cfg.get("work_dir", ""))
        ttk.Entry(w_row, textvariable=self.workdir_var).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(w_row, text="Browse...", command=self._browse_workdir).pack(side=tk.LEFT, padx=(6, 0))

        # Weights
        ttk.Label(frame, text="Weights (used for Exact / Approx / ER / MED / MRED):").pack(anchor=tk.W, pady=(4, 4))
        weights_frame = ttk.Frame(frame)
        weights_frame.pack(fill=tk.BOTH, expand=True)

        in_cols = tt.inputs if tt else list(cfg.get("input_weights", {}).keys())
        out_cols = tt.outputs if tt else list(cfg.get("output_weights", {}).keys())

        self.in_weight_vars: Dict[str, tk.StringVar] = {}
        self.out_weight_vars: Dict[str, tk.StringVar] = {}

        left_w = ttk.LabelFrame(weights_frame, text="Input Weights", padding=8)
        left_w.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        for col in in_cols:
            r = ttk.Frame(left_w)
            r.pack(fill=tk.X, pady=2)
            ttk.Label(r, text=col, width=12).pack(side=tk.LEFT)
            val = cfg.get("input_weights", {}).get(col, 1.0)
            var = tk.StringVar(value=str(val))
            self.in_weight_vars[col] = var
            ttk.Entry(r, textvariable=var, width=10).pack(side=tk.LEFT)

        right_w = ttk.LabelFrame(weights_frame, text="Output Weights", padding=8)
        right_w.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        for idx, col in enumerate(out_cols):
            r = ttk.Frame(right_w)
            r.pack(fill=tk.X, pady=2)
            ttk.Label(r, text=col, width=12).pack(side=tk.LEFT)
            default_w = float(2**idx)
            val = cfg.get("output_weights", {}).get(col, default_w)
            var = tk.StringVar(value=str(val))
            self.out_weight_vars[col] = var
            ttk.Entry(r, textvariable=var, width=10).pack(side=tk.LEFT)

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(btn_row, text="Save", command=self._save).pack(side=tk.RIGHT)
        ttk.Button(btn_row, text="Cancel", command=self.destroy).pack(side=tk.RIGHT, padx=(0, 8))

    def _browse_vivado(self) -> None:
        d = filedialog.askdirectory(title="Select Vivado bin directory")
        if d:
            self.vivado_var.set(d)

    def _browse_workdir(self) -> None:
        d = filedialog.askdirectory(title="Select Working directory")
        if d:
            self.workdir_var.set(d)

    def _save(self) -> None:
        try:
            in_w = {k: float(v.get()) for k, v in self.in_weight_vars.items()}
            out_w = {k: float(v.get()) for k, v in self.out_weight_vars.items()}
        except ValueError as exc:
            messagebox.showerror("Invalid Weight", f"Weights must be numeric: {exc}", parent=self)
            return

        self.cfg["vivado_bin"] = self.vivado_var.get().strip()
        self.cfg["work_dir"] = self.workdir_var.get().strip()
        self.cfg.setdefault("input_weights", {}).update(in_w)
        self.cfg.setdefault("output_weights", {}).update(out_w)
        save_config(self.cfg)
        self.on_save()
        self.destroy()


class BooleanDashboardApp:
    """Main desktop application."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Boolean Generator & Vivado Verification Dashboard")
        self.root.geometry("1180x760")

        self.cfg = load_config()
        self.current_tt: Optional[TruthTable] = None
        self.current_exprs: Dict[str, str] = {}
        self.grid_vars: List[List[tk.StringVar]] = []
        self.grid_headers: List[str] = []
        self.grid_metric_labels: List[Dict[str, tk.Label]] = []
        self.grid_row_entries: List[List[tk.Entry]] = []
        self.num_inputs_var = tk.StringVar(value="")

        self._build_ui()
        self._load_csv_into_grid(_default_5_3_csv())

    def _build_ui(self) -> None:
        # Top bar
        top_bar = ttk.Frame(self.root, padding=(10, 6))
        top_bar.pack(fill=tk.X)
        ttk.Label(
            top_bar,
            text="Boolean Generator & SystemVerilog Dashboard",
            font=("Segoe UI", 13, "bold"),
        ).pack(side=tk.LEFT)
        ttk.Button(top_bar, text="Settings", command=self._open_settings).pack(side=tk.RIGHT)
        ttk.Button(top_bar, text="Reset", command=self._reset_all).pack(side=tk.RIGHT, padx=(0, 8))

        # Notebook tabs
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        self.tab1 = ttk.Frame(self.notebook, padding=10)
        self.tab2 = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.tab1, text="Truth Table -> Boolean")
        self.notebook.add(self.tab2, text="Boolean -> SystemVerilog")

        self._build_tab1()
        self._build_tab2()

    def _build_tab1(self) -> None:
        ctrl = ttk.Frame(self.tab1)
        ctrl.pack(fill=tk.X, pady=(0, 8))

        ttk.Button(ctrl, text="Load CSV / Excel...", command=self._load_csv_file).pack(side=tk.LEFT)
        ttk.Button(ctrl, text="Paste CSV...", command=self._paste_csv_dialog).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(ctrl, text="Boolean -> Truth Table...", command=self._boolean_to_tt_dialog).pack(
            side=tk.LEFT, padx=(6, 0)
        )

        ttk.Label(ctrl, text="Inputs (blank=auto):").pack(side=tk.LEFT, padx=(14, 4))
        ttk.Entry(ctrl, textvariable=self.num_inputs_var, width=5).pack(side=tk.LEFT)

        ttk.Label(ctrl, text="Form:").pack(side=tk.LEFT, padx=(14, 4))
        self.form_var = tk.StringVar(value="SOP")
        ttk.Combobox(ctrl, textvariable=self.form_var, values=["SOP", "POS"], width=6, state="readonly").pack(
            side=tk.LEFT
        )

        ttk.Button(ctrl, text="Generate", command=self._generate_boolean).pack(side=tk.LEFT, padx=(14, 0))
        self.send_tab2_btn = ttk.Button(
            ctrl, text="Send to Tab 2 ->", command=self._send_to_tab2, state=tk.DISABLED
        )
        self.send_tab2_btn.pack(side=tk.RIGHT)

        # Split pane: left = editable grid, right = expressions + self-check
        paned = ttk.PanedWindow(self.tab1, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)

        grid_outer = ttk.LabelFrame(paned, text="Editable Truth Table", padding=6)
        paned.add(grid_outer, weight=3)

        self.grid_canvas = tk.Canvas(grid_outer, highlightthickness=0)
        v_scroll = ttk.Scrollbar(grid_outer, orient=tk.VERTICAL, command=self.grid_canvas.yview)
        h_scroll = ttk.Scrollbar(grid_outer, orient=tk.HORIZONTAL, command=self.grid_canvas.xview)
        self.grid_inner = ttk.Frame(self.grid_canvas)
        self.grid_inner.bind(
            "<Configure>",
            lambda e: self.grid_canvas.configure(scrollregion=self.grid_canvas.bbox("all")),
        )
        self.grid_canvas.create_window((0, 0), window=self.grid_inner, anchor="nw")
        self.grid_canvas.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        v_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        h_scroll.pack(side=tk.BOTTOM, fill=tk.X)
        self.grid_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        right_panel = ttk.LabelFrame(paned, text="Minimized Expressions & Self-Check", padding=8)
        paned.add(right_panel, weight=2)

        self.self_check_label = ttk.Label(
            right_panel, text="Self-check: Not run yet", font=("Segoe UI", 10, "bold")
        )
        self.self_check_label.pack(anchor=tk.W, pady=(0, 6))

        self.expr_text = tk.Text(right_panel, wrap=tk.WORD, font=("Consolas", 10))
        self.expr_text.pack(fill=tk.BOTH, expand=True)

    def _build_tab2(self) -> None:
        top = ttk.Frame(self.tab2)
        top.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(top, text="Module Name:").pack(side=tk.LEFT)
        self.module_name_var = tk.StringVar(value="compressor_5_3")
        ttk.Entry(top, textvariable=self.module_name_var, width=22).pack(side=tk.LEFT, padx=(6, 12))

        self.ports_label = ttk.Label(top, text="Ports: (none)")
        self.ports_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        ttk.Button(top, text="Copy .sv", command=self._copy_sv).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(top, text="Save .sv...", command=self._save_sv).pack(side=tk.LEFT, padx=(6, 0))
        self.verify_btn = ttk.Button(top, text="Verify in Vivado", command=self._verify_in_vivado)
        self.verify_btn.pack(side=tk.LEFT, padx=(10, 0))

        # Main split: left = SV code + Expressions, right = Results table + Metrics + Logs
        paned = ttk.PanedWindow(self.tab2, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(paned)
        paned.add(left, weight=2)

        sv_frame = ttk.LabelFrame(left, text="Generated SystemVerilog (.sv)", padding=6)
        sv_frame.pack(fill=tk.BOTH, expand=True)
        self.sv_text = tk.Text(sv_frame, wrap=tk.WORD, font=("Consolas", 10))
        self.sv_text.pack(fill=tk.BOTH, expand=True)

        right = ttk.Frame(paned)
        paned.add(right, weight=3)

        metrics_frame = ttk.LabelFrame(right, text="Simulated Metrics", padding=8)
        metrics_frame.pack(fill=tk.X, pady=(0, 6))
        self.metrics_label = ttk.Label(
            metrics_frame,
            text="ER: -   |   MED: -   |   MRED: -",
            font=("Segoe UI", 10, "bold"),
        )
        self.metrics_label.pack(anchor=tk.W)
        ttk.Label(
            metrics_frame,
            text="Convention: ED = |exact - approx|; ER = fraction(ED != 0); MED = mean(ED); "
            "MRED = mean(ED / exact), skipping rows where exact = 0.",
            font=("Segoe UI", 8),
        ).pack(anchor=tk.W, pady=(2, 0))

        # Per-row pass/fail table
        table_frame = ttk.LabelFrame(right, text="Per-Row Vivado Simulation Comparison", padding=6)
        table_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 6))
        cols = ("row", "inputs", "expected", "simulated", "status")
        self.sim_tree = ttk.Treeview(table_frame, columns=cols, show="headings", height=10)
        for c, w in [("row", 45), ("inputs", 130), ("expected", 110), ("simulated", 110), ("status", 70)]:
            self.sim_tree.heading(c, text=c.capitalize())
            self.sim_tree.column(c, width=w, anchor=tk.CENTER)
        tree_scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.sim_tree.yview)
        self.sim_tree.configure(yscrollcommand=tree_scroll.set)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.sim_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Log panel
        log_frame = ttk.LabelFrame(right, text="Vivado Raw Log", padding=6)
        log_frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(log_frame, wrap=tk.WORD, height=8, font=("Consolas", 9))
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def _load_csv_into_grid(self, csv_text: str) -> None:
        num_in_str = self.num_inputs_var.get().strip()
        num_in = int(num_in_str) if num_in_str else None
        tt = parse_csv_truth_table(csv_text, num_inputs=num_in)
        self.current_tt = tt
        self.current_exprs = {}
        self.grid_headers = tt.inputs + tt.outputs
        self.self_check_label.configure(text="Self-check: Not run yet", foreground="black")
        self.expr_text.delete("1.0", tk.END)
        self.send_tab2_btn.configure(state=tk.DISABLED)

        for child in self.grid_inner.winfo_children():
            child.destroy()
        self.grid_vars.clear()
        self.grid_metric_labels.clear()
        self.grid_row_entries.clear()

        display_headers = (
            ["Decimal"]
            + tt.inputs
            + tt.outputs
            + ["Exact Sum", "Approx Sum", "ED", "Is Error"]
        )
        n_in = len(tt.inputs)
        n_out = len(tt.outputs)

        for c_idx, h in enumerate(display_headers):
            if c_idx == 0:
                bg = "#eaeaea"
            elif c_idx <= n_in:
                bg = "#d9e8fb"
            elif c_idx <= n_in + n_out:
                bg = "#e2f3d9"
            else:
                bg = "#f3e5f5"
            lbl = tk.Label(
                self.grid_inner,
                text=h,
                font=("Segoe UI", 9, "bold"),
                bg=bg,
                relief=tk.RIDGE,
                width=9 if c_idx > n_in + n_out else 7,
            )
            lbl.grid(row=0, column=c_idx, sticky="nsew", padx=1, pady=1)

        for r_idx in range(len(tt.input_rows)):
            in_vals = tt.input_rows[r_idx]
            dec_val = sum(b << (n_in - 1 - i) for i, b in enumerate(in_vals))
            dec_lbl = tk.Label(
                self.grid_inner, text=str(dec_val), width=7, relief=tk.RIDGE, bg="#f7f7f7"
            )
            dec_lbl.grid(row=r_idx + 1, column=0, sticky="nsew", padx=1, pady=1)

            row_vals = [str(v) for v in in_vals] + tt.output_rows[r_idx]
            row_vars: List[tk.StringVar] = []
            row_entries: List[tk.Entry] = []
            for c_idx, val in enumerate(row_vals):
                var = tk.StringVar(value=val)
                row_vars.append(var)
                ent = tk.Entry(
                    self.grid_inner, textvariable=var, width=7, justify=tk.CENTER, relief=tk.SUNKEN
                )
                ent.grid(row=r_idx + 1, column=c_idx + 1, padx=1, pady=1)
                row_entries.append(ent)
                var.trace_add("write", lambda *_args, r=r_idx: self._update_row_metrics(r))

            self.grid_vars.append(row_vars)
            self.grid_row_entries.append(row_entries)

            m_labels: Dict[str, tk.Label] = {}
            for m_offset, m_key in enumerate(["exact", "approx", "ed", "is_error"]):
                ml = tk.Label(self.grid_inner, text="-", width=9, relief=tk.RIDGE, bg="#ffffff")
                ml.grid(row=r_idx + 1, column=1 + n_in + n_out + m_offset, sticky="nsew", padx=1, pady=1)
                m_labels[m_key] = ml
            self.grid_metric_labels.append(m_labels)
            self._update_row_metrics(r_idx)

    def _update_row_metrics(self, r_idx: int) -> None:
        if not self.current_tt or r_idx >= len(self.grid_vars):
            return
        tt = self.current_tt
        n_in = len(tt.inputs)
        row_vars = self.grid_vars[r_idx]
        m_labels = self.grid_metric_labels[r_idx]

        in_w = self.cfg.get("input_weights", {})
        out_w = self.cfg.get("output_weights", {})

        try:
            in_vals = [int(row_vars[i].get().strip()) for i in range(n_in)]
            exact = sum(float(in_w.get(tt.inputs[i], 1.0)) * in_vals[i] for i in range(n_in))
        except ValueError:
            for ml in m_labels.values():
                ml.configure(text="?", bg="#ffffff")
            return

        approx = 0.0
        has_x = False
        for j, out_name in enumerate(tt.outputs):
            val_str = row_vars[n_in + j].get().strip().lower()
            if val_str == "x":
                has_x = True
                break
            if val_str not in ("0", "1"):
                for ml in m_labels.values():
                    ml.configure(text="?", bg="#ffffff")
                return
            w = float(out_w.get(out_name, 2**j))
            approx += w * int(val_str)

        exact_str = f"{exact:g}"
        if has_x:
            m_labels["exact"].configure(text=exact_str, bg="#ffffff")
            m_labels["approx"].configure(text="x", bg="#ffffff")
            m_labels["ed"].configure(text="-", bg="#ffffff")
            m_labels["is_error"].configure(text="-", bg="#ffffff")
            return

        ed = abs(exact - approx)
        is_err = ed != 0
        row_bg = "#fff59d" if is_err else "#ffffff"

        m_labels["exact"].configure(text=exact_str, bg=row_bg)
        m_labels["approx"].configure(text=f"{approx:g}", bg=row_bg)
        m_labels["ed"].configure(text=f"{ed:g}", bg=row_bg)
        m_labels["is_error"].configure(text="TRUE" if is_err else "FALSE", bg=row_bg)
        for ent in self.grid_row_entries[r_idx]:
            ent.configure(bg=row_bg)

    def _grid_to_csv(self) -> str:
        lines = [",".join(self.grid_headers)]
        for row_vars in self.grid_vars:
            lines.append(",".join(v.get().strip() for v in row_vars))
        return "\n".join(lines)

    def _load_csv_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Open Truth Table (CSV or Excel)",
            filetypes=[
                ("Truth Table files", "*.csv;*.xlsx;*.xlsm"),
                ("CSV files", "*.csv"),
                ("Excel files", "*.xlsx;*.xlsm"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        try:
            if path.lower().endswith((".xlsx", ".xlsm")):
                num_in_str = self.num_inputs_var.get().strip()
                num_in = int(num_in_str) if num_in_str else None
                tt = parse_excel_truth_table(path, num_inputs=num_in)
                csv_lines = [",".join(tt.inputs + tt.outputs)]
                for in_r, out_r in zip(tt.input_rows, tt.output_rows):
                    csv_lines.append(",".join([str(v) for v in in_r] + out_r))
                self._load_csv_into_grid("\n".join(csv_lines))
            else:
                with open(path, "r", encoding="utf-8") as f:
                    self._load_csv_into_grid(f.read())
        except Exception as exc:
            messagebox.showerror("File Load Error", str(exc))

    def _paste_csv_dialog(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Paste CSV Truth Table")
        dlg.geometry("500x360")
        dlg.transient(self.root)
        dlg.grab_set()

        txt = tk.Text(dlg, font=("Consolas", 10))
        txt.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        def _apply() -> None:
            try:
                self._load_csv_into_grid(txt.get("1.0", tk.END))
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("CSV Parse Error", str(exc), parent=dlg)

        ttk.Button(dlg, text="Load", command=_apply).pack(pady=(0, 10))

    def _boolean_to_tt_dialog(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Boolean -> Truth Table")
        dlg.geometry("560x400")
        dlg.transient(self.root)
        dlg.grab_set()

        frame = ttk.Frame(dlg, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text="Input names (comma-separated, MSB first):").pack(anchor=tk.W)
        default_ins = ", ".join(self.current_tt.inputs) if self.current_tt else "a, b"
        in_var = tk.StringVar(value=default_ins)
        ttk.Entry(frame, textvariable=in_var).pack(fill=tk.X, pady=(2, 8))

        ttk.Label(
            frame,
            text="Boolean expressions (one per line: output = expr; operators: ~, &, |, ^, 1'b0, 1'b1):",
        ).pack(anchor=tk.W)
        txt = tk.Text(frame, font=("Consolas", 10))
        txt.pack(fill=tk.BOTH, expand=True, pady=(2, 8))
        if self.current_exprs:
            for k, v in self.current_exprs.items():
                txt.insert(tk.END, f"{k} = {v}\n")
        else:
            txt.insert(tk.END, "sum = a ^ b\ncarry = a & b\n")

        def _apply() -> None:
            try:
                inputs = [s.strip() for s in in_var.get().split(",") if s.strip()]
                tt, exprs = generate_truth_table_from_expressions(inputs, txt.get("1.0", tk.END))
                csv_lines = [",".join(tt.inputs + tt.outputs)]
                for in_r, out_r in zip(tt.input_rows, tt.output_rows):
                    csv_lines.append(",".join([str(v) for v in in_r] + out_r))
                self.num_inputs_var.set(str(len(tt.inputs)))
                self._load_csv_into_grid("\n".join(csv_lines))
                self.current_tt = tt
                self.current_exprs = exprs
                self.self_check_label.configure(
                    text=f"Self-check: PASS ({len(tt.input_rows)} rows generated from Boolean)",
                    foreground="green",
                )
                self.expr_text.delete("1.0", tk.END)
                for out_name, expr in exprs.items():
                    self.expr_text.insert(tk.END, f"{out_name} = {expr}\n\n")
                self.send_tab2_btn.configure(state=tk.NORMAL)
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Boolean Parse Error", str(exc), parent=dlg)

        ttk.Button(frame, text="Generate Truth Table", command=_apply).pack(anchor=tk.E)

    def _generate_boolean(self) -> None:
        try:
            num_in_str = self.num_inputs_var.get().strip()
            num_in = int(num_in_str) if num_in_str else None
            tt = parse_csv_truth_table(self._grid_to_csv(), num_inputs=num_in)
            exprs = minimize_truth_table(tt, form=self.form_var.get())
            self_check(tt, exprs)
        except Exception as exc:
            self.self_check_label.configure(text=f"Self-check: FAIL ({exc})", foreground="red")
            self.send_tab2_btn.configure(state=tk.DISABLED)
            messagebox.showerror("Generation / Self-Check Error", str(exc))
            return

        self.current_tt = tt
        self.current_exprs = exprs
        self.self_check_label.configure(
            text=f"Self-check: PASS ({len(tt.input_rows)} rows verified)",
            foreground="green",
        )
        self.expr_text.delete("1.0", tk.END)
        for out_name, expr in exprs.items():
            self.expr_text.insert(tk.END, f"{out_name} = {expr}\n\n")
        self.send_tab2_btn.configure(state=tk.NORMAL)

    def _send_to_tab2(self) -> None:
        if not self.current_tt or not self.current_exprs:
            return
        mod_name = self.module_name_var.get().strip() or "generated_module"
        sv_code = generate_sv_module(mod_name, self.current_tt.inputs, self.current_tt.outputs, self.current_exprs)
        self.sv_text.delete("1.0", tk.END)
        self.sv_text.insert("1.0", sv_code)
        self.ports_label.configure(
            text=f"Inputs: {', '.join(self.current_tt.inputs)}  |  Outputs: {', '.join(self.current_tt.outputs)}"
        )
        for item in self.sim_tree.get_children():
            self.sim_tree.delete(item)
        self.metrics_label.configure(text="ER: -   |   MED: -   |   MRED: -")
        self.log_text.delete("1.0", tk.END)
        self.log_text.insert(tk.END, "Ready. Click 'Verify in Vivado' to simulate.\n")
        self.notebook.select(self.tab2)

    def _copy_sv(self) -> None:
        code = self.sv_text.get("1.0", tk.END).strip()
        if code:
            self.root.clipboard_clear()
            self.root.clipboard_append(code)
            messagebox.showinfo("Copied", "SystemVerilog code copied to clipboard.")

    def _save_sv(self) -> None:
        code = self.sv_text.get("1.0", tk.END).strip()
        if not code:
            return
        mod_name = self.module_name_var.get().strip() or "generated_module"
        path = filedialog.asksaveasfilename(
            defaultextension=".sv",
            initialfile=f"{mod_name}.sv",
            filetypes=[("SystemVerilog files", "*.sv"), ("All files", "*.*")],
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(code + "\n")

    def _verify_in_vivado(self) -> None:
        if not self.current_tt or not self.current_exprs:
            messagebox.showwarning("Not Ready", "Generate Boolean expressions in Tab 1 first.")
            return

        mod_name = self.module_name_var.get().strip() or "generated_module"
        sv_code = self.sv_text.get("1.0", tk.END).strip()
        if not sv_code:
            sv_code = generate_sv_module(mod_name, self.current_tt.inputs, self.current_tt.outputs, self.current_exprs)
        tb_code = generate_sv_testbench(mod_name, self.current_tt.inputs, self.current_tt.outputs)

        self.verify_btn.configure(state=tk.DISABLED)
        self.log_text.delete("1.0", tk.END)
        self.log_text.insert(tk.END, "Running Vivado simulation (xvlog -> xelab -> xsim)...\n")

        def _on_done(res: VivadoResult) -> None:
            self.root.after(0, lambda: self._handle_vivado_result(res))

        run_vivado_simulation_async(
            sv_module_code=sv_code,
            sv_tb_code=tb_code,
            module_name=mod_name,
            tt=self.current_tt,
            vivado_bin=self.cfg.get("vivado_bin", ""),
            work_dir=self.cfg.get("work_dir", "") or None,
            on_complete=_on_done,
        )

    def _handle_vivado_result(self, res: VivadoResult) -> None:
        self.verify_btn.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.insert(tk.END, res.raw_log)

        for item in self.sim_tree.get_children():
            self.sim_tree.delete(item)

        if not res.success:
            self.metrics_label.configure(text="ER: -   |   MED: -   |   MRED: -")
            messagebox.showerror("Vivado Simulation Error", res.error_message or "Unknown Vivado error")
            return

        for comp in res.comparisons:
            in_str = "".join(str(comp.inputs[k]) for k in self.current_tt.inputs)
            exp_str = "".join(comp.expected[k] for k in self.current_tt.outputs)
            sim_str = "".join(str(comp.simulated[k]) for k in self.current_tt.outputs)
            status = "PASS" if comp.passed else "FAIL"
            self.sim_tree.insert("", tk.END, values=(comp.row_idx, in_str, exp_str, sim_str, status))

        # Compute ER/MED/MRED from SIMULATED outputs
        in_w = {k: float(self.cfg.get("input_weights", {}).get(k, 1.0)) for k in self.current_tt.inputs}
        out_w = {
            k: float(self.cfg.get("output_weights", {}).get(k, 2**idx))
            for idx, k in enumerate(self.current_tt.outputs)
        }
        m = compute_metrics(self.current_tt, in_w, out_w, sim_outputs=res.sim_outputs)
        self.metrics_label.configure(
            text=f"ER: {m.er:.4f} ({m.error_count}/{m.total_rows})   |   "
            f"MED: {m.med:.4f}   |   MRED: {m.mred:.4f} (skipped {m.mred_skipped_zero_exact} exact=0 rows)"
        )

    def _reset_all(self) -> None:
        self.current_tt = None
        self.current_exprs = {}
        self.num_inputs_var.set("")
        self.grid_headers = []
        self.grid_vars.clear()
        self.grid_metric_labels.clear()
        self.grid_row_entries.clear()
        for child in self.grid_inner.winfo_children():
            child.destroy()

        self.self_check_label.configure(text="Self-check: Not run yet", foreground="black")
        self.expr_text.delete("1.0", tk.END)
        self.send_tab2_btn.configure(state=tk.DISABLED)

        self.sv_text.delete("1.0", tk.END)
        self.ports_label.configure(text="Ports: (none)")
        for item in self.sim_tree.get_children():
            self.sim_tree.delete(item)
        self.metrics_label.configure(text="ER: -   |   MED: -   |   MRED: -")
        self.log_text.delete("1.0", tk.END)

    def _open_settings(self) -> None:
        def _refresh_all() -> None:
            for r_idx in range(len(self.grid_vars)):
                self._update_row_metrics(r_idx)

        SettingsDialog(self.root, self.cfg, self.current_tt, on_save=_refresh_all)


def main() -> None:
    if HAS_CTK:
        root = ctk.CTk()
    else:
        root = tk.Tk()
    BooleanDashboardApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

