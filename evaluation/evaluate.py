import argparse
import csv
import json
import math
import os
import sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from cryptc_sim import config as C

SWEEPS = C.SWEEPS
INSTALLATION_KEY = ["freq_hz", "v_tx", "c_comp_detune", "z_tx_detune", "z_rx_detune", "z_tx_dc"]
POSITIONS = {1: "between_train_and_rx", -1: "behind_train", 0: "at_train"}
TOLERANCES = [0.0001, 0.0005, 0.001, 0.005, 0.01, 0.02, 0.05, 0.1]
TOLERANCE_GRID = sorted({10 ** (x / 10) for x in range(-40, -9)} | set(TOLERANCES))
ATTACK_CMAP = ["#FFFFFF", "#FFD6D6", "#EC0001"]
STACK_WIDTH = 3.7
STACK_HEIGHT = 1.0
STACK_SHEAR = -0.6
STACK_GAP = 0.6
STACK_LEVELS = [0.5, 1.0, 3.0, 10.0]


def read_groups(path):
    with open(path, newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        col = {name: i for i, name in enumerate(header)}
        key_idx = [col[k] for k in INSTALLATION_KEY]
        group, key = [], None
        for row in reader:
            row_key = tuple(row[i] for i in key_idx)
            if row_key != key and group:
                yield col, group
                group = []
            key = row_key
            group.append(row)
        if group:
            yield col, group


def to_float(value):
    return float(value) if value not in ("", None) else math.nan


class Installation:
    def __init__(self, col, rows, domain):
        self.col = col
        self.rows = rows
        self.domain = domain
        self.power_col = col["p_rx_w_mid"] if domain == "af" else col["p_rx_w"]
        self.amp_col = col["v_rx_mag_mid"] if domain == "af" else col["v_rx"]
        self.z_col = col["z_track_ohm_mid"] if domain == "af" else col["z_track_ohm"]
        cases = defaultdict(list)
        for row in rows:
            cases[row[col["case"]]].append(row)
        self.cases = cases
        free = [self.amplitude(r) for r in cases.get("free", [])]
        occupied = [self.amplitude(r) for r in cases.get("occupied", [])]
        self.complete = bool(free) and bool(occupied) and all(math.isfinite(v) for v in free + occupied)
        if not self.complete:
            self.calibrated = False
            return
        self.a_free = float(np.mean(free))
        self.a_occupied = float(np.mean(occupied))
        self.threshold = 0.5 * (min(free) + max(occupied))
        self.margin_db = 20.0 * math.log10(min(free) / max(occupied)) if min(free) > 0 and max(occupied) > 0 else -math.inf
        self.calibrated = min(free) > max(occupied)
        self.reference = cases["free"][0]

    def amplitude(self, row):
        return abs(to_float(row[self.amp_col]))

    def value(self, row, name):
        return to_float(row[self.col[name]])

    def power(self, row):
        return to_float(row[self.power_col])

    def key(self):
        return tuple(self.rows[0][self.col[k]] for k in INSTALLATION_KEY)

    def deltas(self, row):
        ref = self.reference
        z = to_float(row[self.z_col]) / to_float(ref[self.z_col])
        if self.domain == "af":
            v_ref = self.value(ref, "v_rx_mag_mid")
            h = self.value(row, "v_rx_mag_mid") / v_ref
            phase_ref = math.atan2(self.value(ref, "v_rx_im_mid"), self.value(ref, "v_rx_re_mid"))
            phase = math.atan2(self.value(row, "v_rx_im_mid"), self.value(row, "v_rx_re_mid"))
            dphi = math.degrees(abs((phase - phase_ref + math.pi) % (2 * math.pi) - math.pi))
        else:
            h = abs(self.value(row, "v_rx")) / abs(self.value(ref, "v_rx"))
            dphi = math.nan
        return abs(1.0 - z), abs(1.0 - h), dphi


class Counter2D:
    def __init__(self):
        self.total = defaultdict(int)
        self.success = defaultdict(int)

    def add(self, key, success):
        self.total[key] += 1
        self.success[key] += int(success)

    def asr(self, key):
        return self.success[key] / self.total[key] if self.total[key] else math.nan

    def overall(self):
        t = sum(self.total.values())
        return sum(self.success.values()) / t if t else math.nan


class Evaluation:
    def __init__(self, results_dir, out_dir):
        self.results_dir = results_dir
        self.out_dir = out_dir
        self.summary = {}
        self.calibration = {}
        self.signal = {}
        self.impedance = {}
        self.bridge = {}
        self.bridge_by_freq = {}
        self.bridge_by_detune = {}
        self.bridge_by_r = {}
        self.bridge_r_max = {}
        self.deltas = {"af": [], "dc": []}
        self.delta_case = {"af": [], "dc": []}
        os.makedirs(out_dir, exist_ok=True)
        os.makedirs(os.path.join(out_dir, "figures"), exist_ok=True)

    def csv_path(self, sweep):
        return os.path.join(self.results_dir, sweep, "simulation_results.csv")

    def run(self):
        for sweep in SWEEPS:
            path = self.csv_path(sweep)
            if not os.path.exists(path):
                print(f"[{sweep}] missing, skipped", flush=True)
                continue
            self.evaluate_sweep(sweep, path)
        self.write_calibration()
        self.write_signal()
        self.write_impedance()
        self.write_bridge()
        self.write_all_systems()
        self.write_detection()
        self.write_paper_data()
        with open(os.path.join(self.out_dir, "summary.json"), "w") as f:
            json.dump(self.summary, f, indent=2)
        print(json.dumps(self.summary, indent=2))

    def evaluate_sweep(self, sweep, path):
        kind, domain = sweep.split("_")
        stats = {"installations": 0, "incomplete": 0, "calibrated": 0, "rows": 0}
        calib_rows = []
        for col, rows in read_groups(path):
            stats["installations"] += 1
            stats["rows"] += len(rows)
            inst = Installation(col, rows, domain)
            if not inst.complete:
                stats["incomplete"] += 1
                continue
            calib_rows.append((inst.key(), inst.a_free, inst.a_occupied, inst.margin_db, inst.calibrated))
            if not inst.calibrated:
                continue
            stats["calibrated"] += 1
            if kind == "signal":
                self.evaluate_signal(inst, domain)
            elif kind == "impedance":
                self.evaluate_impedance(inst, domain)
            elif kind == "bridge":
                self.evaluate_bridge(inst, domain)
            if stats["installations"] % 500 == 0:
                print(f"[{sweep}] {stats['installations']:,} installations, {stats['rows']:,} rows", flush=True)
        self.calibration[sweep] = calib_rows
        self.summary[sweep] = stats
        print(f"[{sweep}] done: {stats}", flush=True)

    def evaluate_signal(self, inst, domain):
        counter = self.signal.setdefault(domain, Counter2D())
        by_freq = self.signal.setdefault(domain + "_freq", Counter2D())
        by_adv = self.signal.setdefault(domain + "_adv", Counter2D())
        for row in inst.cases.get("signal", []):
            success = inst.amplitude(row) > inst.threshold
            src = int(inst.value(row, "source_tap"))
            ax = int(inst.value(row, "axle_tap"))
            counter.add((src, ax), success)
            by_freq.add((inst.value(row, "freq_hz"), POSITIONS[(src > ax) - (src < ax)]), success)
            by_adv.add((inst.value(row, "v_adv_detune"), src, ax), success)

    def evaluate_impedance(self, inst, domain):
        counter = self.impedance.setdefault(domain, Counter2D())
        for row in inst.cases.get("impedance", []):
            success = inst.amplitude(row) < inst.threshold
            counter.add((int(inst.value(row, "inj_tap")), inst.value(row, "r_inj")), success)

    def evaluate_bridge(self, inst, domain):
        counter = self.bridge.setdefault(domain, Counter2D())
        by_freq = self.bridge_by_freq.setdefault(domain, Counter2D())
        by_detune = self.bridge_by_detune.setdefault(domain, Counter2D())
        by_r = self.bridge_by_r.setdefault(domain, Counter2D())
        r_max = self.bridge_r_max.setdefault(domain, [])
        best = {}
        for row in inst.cases.get("bridge_occupied", []):
            success = inst.amplitude(row) > inst.threshold
            case = (inst.value(row, "bridge_z0_factor"), inst.value(row, "bridge_r_per_m"))
            counter.add((case, int(inst.value(row, "axle_tap"))), success)
            by_r.add((case[1], int(inst.value(row, "axle_tap"))), success)
            if success:
                best[case[0]] = max(best.get(case[0], 0.0), case[1])
                self.deltas[domain].append(inst.deltas(row))
                self.delta_case[domain].append(case)
            by_freq.add((case, inst.value(row, "freq_hz")), success)
            by_detune.add((case, inst.value(row, "c_comp_detune")), success)
        for factor in sorted({inst.value(r, "bridge_z0_factor") for r in inst.cases.get("bridge_occupied", [])}):
            r_max.append((inst.key(), factor, best.get(factor, 0.0)))

    def write_calibration(self):
        for sweep, rows in self.calibration.items():
            with open(os.path.join(self.out_dir, f"calibration_{sweep}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(INSTALLATION_KEY + ["u_rx_free_v", "u_rx_occupied_v", "margin_db", "calibrated"])
                for key, p_free, p_occ, margin, ok in rows:
                    w.writerow(list(key) + [f"{p_free:.9g}", f"{p_occ:.9g}", f"{margin:.4f}", int(ok)])
            margins = np.array([r[3] for r in rows if math.isfinite(r[3])])
            if len(margins):
                self.summary[sweep]["margin_db_min"] = float(margins.min())
                self.summary[sweep]["margin_db_median"] = float(np.median(margins))
        self.plot_calibration()

    def plot_calibration(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        rows = self.calibration.get("benign_af")
        if not rows:
            return
        by_freq = defaultdict(list)
        for key, _, _, margin, _ in rows:
            if math.isfinite(margin):
                by_freq[float(key[0])].append(margin)
        freqs = sorted(by_freq)
        fig, ax = plt.subplots(figsize=(6, 3.5))
        ax.plot(freqs, [np.median(by_freq[f]) for f in freqs], color="#0065bd", label="median")
        ax.fill_between(freqs, [np.min(by_freq[f]) for f in freqs], [np.max(by_freq[f]) for f in freqs], color="#0065bd", alpha=0.2, label="min–max")
        ax.axhline(0.0, color="#EC0001", linewidth=1)
        ax.set_xlabel("sensing frequency [Hz]")
        ax.set_ylabel("free/occupied separation [dB]")
        ax.legend()
        fig.tight_layout()
        fig.savefig(os.path.join(self.out_dir, "figures", "calibration_margin_af.png"), dpi=300)
        plt.close(fig)

    def heatmap(self, matrix, x_vals, y_vals, name, x_label, y_label, log_x=False):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import LinearSegmentedColormap
        cmap = LinearSegmentedColormap.from_list("attack", ATTACK_CMAP)
        x_edges = edges(x_vals, log_x)
        y_edges = edges(y_vals, False)
        for numbered in (False, True):
            fig, ax = plt.subplots(figsize=(10, 5.625), dpi=600)
            ax.pcolormesh(x_edges, y_edges, matrix, cmap=cmap, vmin=0.0, vmax=1.0, shading="auto")
            if log_x:
                ax.set_xscale("log")
            for y in y_edges:
                ax.hlines(y, x_edges[0], x_edges[-1], linestyles="--", linewidth=0.4, color="0.6", alpha=0.5)
            if numbered:
                ax.set_xlabel(x_label)
                ax.set_ylabel(y_label)
                fig.colorbar(ax.collections[0], ax=ax, label="attack success rate")
                fig.tight_layout()
            else:
                ax.set_xticks([])
                ax.set_yticks([])
                for spine in ax.spines.values():
                    spine.set_visible(False)
                fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
            suffix = "_numbered" if numbered else ""
            fig.savefig(os.path.join(self.out_dir, "figures", f"{name}{suffix}.png"), dpi=600, bbox_inches="tight", pad_inches=0.01)
            plt.close(fig)

    def signal_stack(self, levels, slices, name):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import LinearSegmentedColormap
        from matplotlib.patches import Polygon
        cmap = LinearSegmentedColormap.from_list("attack", ATTACK_CMAP)
        n = len(slices[0])
        w, h, sh, gap = STACK_WIDTH, STACK_HEIGHT, STACK_SHEAR, STACK_GAP
        x_min = min(0.0, sh * h)
        x_max = max(w, w + sh * h)
        total_h = (len(levels) - 1) * gap + h
        xs = np.linspace(0.0, w, n + 1)
        ys = np.linspace(0.0, h, n + 1)
        grid_x, grid_y = np.meshgrid(xs, ys)
        for labelled in (False, True):
            if labelled:
                fig = plt.figure(figsize=(x_max - x_min + 2.6, total_h + 0.8), dpi=600)
                ax = fig.add_axes([0, 0, 1, 1])
                ax.set_xlim(x_min - 1.0, x_max + 1.6)
                ax.set_ylim(-0.5, total_h + 0.3)
            else:
                fig = plt.figure(figsize=(x_max - x_min, total_h), dpi=600)
                ax = fig.add_axes([0, 0, 1, 1])
                ax.set_xlim(x_min, x_max)
                ax.set_ylim(0.0, total_h)
            for i, (level, matrix) in enumerate(zip(levels, slices)):
                oy = i * gap
                ax.pcolormesh(grid_x + sh * grid_y, grid_y + oy, matrix, cmap=cmap, vmin=0.0, vmax=1.0, shading="flat", edgecolors="none", zorder=2 * i, antialiased=False)
                ax.add_patch(Polygon([(0, oy), (w, oy), (w + sh * h, oy + h), (sh * h, oy + h)], fill=False, ec="0.2", lw=0.7, zorder=2 * i + 1))
                ax.plot([0, w + sh * h], [oy, oy + h], color="k", ls=(0, (4, 2.5)), lw=0.9, zorder=2 * i + 1)
                if labelled:
                    ax.plot([w + 0.05, x_max + 0.4], [oy, oy], color="0.45", lw=0.5, ls=":", zorder=1)
                    ax.text(x_max + 0.48, oy, f"{level:g}x", fontsize=8, ha="left", va="center")
            if labelled:
                ax.annotate("", xy=(x_max + 0.4, total_h - 0.4), xytext=(x_max + 0.4, -0.15), arrowprops=dict(arrowstyle="->", lw=1.0, color="0.2"), zorder=1)
                ax.text(x_max + 1.2, total_h / 2, "adversary amplitude / transmitter amplitude", rotation=90, fontsize=8, va="center", ha="center")
                ax.annotate("", xy=(w + 0.18, 0), xytext=(0, 0), arrowprops=dict(arrowstyle="->", lw=1.0), zorder=1.5)
                ax.text(w / 2, -0.25, "source tap", fontsize=8, ha="center")
                ax.annotate("", xy=(sh * (h + 0.15), h + 0.15), xytext=(0, 0), arrowprops=dict(arrowstyle="->", lw=1.0), zorder=1.5)
                ax.text(sh * h * 0.5 - 0.3, h * 0.5, "axle tap", fontsize=8, rotation=math.degrees(math.atan2(h, sh * h)) - 180, ha="center", va="center")
            ax.set_aspect("equal")
            ax.axis("off")
            suffix = "_labelled" if labelled else ""
            fig.savefig(os.path.join(self.out_dir, "figures", f"{name}{suffix}.png"), dpi=600)
            plt.close(fig)

    def write_signal(self):
        taps = list(range(C.N_TAPS))
        for domain, counter in self.signal.items():
            if domain.endswith("_freq") or domain.endswith("_adv"):
                continue
            matrix = np.full((len(taps), len(taps)), np.nan)
            with open(os.path.join(self.out_dir, f"signal_asr_{domain}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["source_tap", "axle_tap", "total", "success", "asr"])
                for (src, ax), total in sorted(counter.total.items()):
                    matrix[ax, src] = counter.asr((src, ax))
                    w.writerow([src, ax, total, counter.success[(src, ax)], f"{counter.asr((src, ax)):.6f}"])
            between = [matrix[ax, src] for src in taps for ax in taps if src > ax and math.isfinite(matrix[ax, src])]
            behind = [matrix[ax, src] for src in taps for ax in taps if src < ax and math.isfinite(matrix[ax, src])]
            at_train = [matrix[ax, ax] for ax in taps if math.isfinite(matrix[ax, ax])]
            self.summary[f"signal_{domain}"].update(
                asr_overall=counter.overall(),
                asr_source_between_train_and_rx=float(np.mean(between)) if between else math.nan,
                asr_source_behind_train=float(np.mean(behind)) if behind else math.nan,
                asr_source_at_train=float(np.mean(at_train)) if at_train else math.nan,
            )
            self.heatmap(matrix, taps, taps, f"signal_asr_{domain}", "source tap", "axle tap")
            by_freq = self.signal.get(domain + "_freq")
            with open(os.path.join(self.out_dir, f"signal_asr_by_frequency_{domain}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["freq_hz", "source_position", "total", "success", "asr"])
                for (freq, position), total in sorted(by_freq.total.items()):
                    w.writerow([freq, position, total, by_freq.success[(freq, position)], f"{by_freq.asr((freq, position)):.6f}"])
            by_adv = self.signal.get(domain + "_adv")
            with open(os.path.join(self.out_dir, f"signal_asr_by_adversary_{domain}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["v_adv_detune", "source_tap", "axle_tap", "total", "success", "asr"])
                for key, total in sorted(by_adv.total.items()):
                    w.writerow([f"{key[0]:g}", key[1], key[2], total, by_adv.success[key], f"{by_adv.asr(key):.6f}"])
            levels = [dv for dv in sorted({k[0] for k in by_adv.total}) if dv in STACK_LEVELS]
            slices = []
            for dv in levels:
                m = np.full((len(taps), len(taps)), np.nan)
                for src in taps:
                    for ax in taps:
                        m[ax, src] = by_adv.asr((dv, src, ax))
                slices.append(m)
            self.signal_stack(levels, slices, f"signal_asr_stack_{domain}")

    def lines_figure(self, series, x_vals, name, x_label, y_label, legend_title):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        for numbered in (False, True):
            fig, ax = plt.subplots(figsize=(10, 5.625))
            for label, ys in series:
                ax.plot(x_vals, ys, color="black", linewidth=1.5, zorder=1)
                ax.scatter(x_vals, ys, c=[(1.0, 1.0 - v, 1.0 - v) for v in ys], edgecolors="black", s=80, zorder=2, label=label)
            ax.set_xlim(min(x_vals), max(x_vals))
            ax.set_ylim(-0.02, 1.02)
            if numbered:
                ax.set_xlabel(x_label)
                ax.set_ylabel(y_label)
                ax.legend(title=legend_title, fontsize=8)
                fig.tight_layout()
            else:
                ax.set_xticks([])
                ax.set_yticks([])
                for spine in ax.spines.values():
                    spine.set_visible(False)
                fig.tight_layout(pad=0)
            suffix = "_numbered" if numbered else ""
            fig.savefig(os.path.join(self.out_dir, "figures", f"{name}{suffix}.png"), dpi=600, bbox_inches="tight", pad_inches=0)
            plt.close(fig)

    def write_impedance(self):
        taps = list(range(C.N_TAPS))
        for domain, counter in self.impedance.items():
            r_values = sorted({k[1] for k in counter.total})
            with open(os.path.join(self.out_dir, f"impedance_asr_{domain}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["inj_tap", "r_inj_ohm", "total", "success", "asr"])
                for (tap, r), total in sorted(counter.total.items()):
                    w.writerow([tap, r, total, counter.success[(tap, r)], f"{counter.asr((tap, r)):.6f}"])
            self.summary[f"impedance_{domain}"].update(
                asr_overall=counter.overall(),
                asr_by_r_inj={str(r): float(np.mean([counter.asr((t, r)) for t in taps if (t, r) in counter.total])) for r in r_values},
            )
            series = [(f"{r:g} Ω", [counter.asr((t, r)) for t in taps]) for r in r_values]
            self.lines_figure(series, taps, f"impedance_asr_{domain}", "injection tap", "attack success rate", "R_inj")

    def write_bridge(self):
        taps = list(range(C.N_TAPS))
        for domain, counter in self.bridge.items():
            cases = sorted({k[0] for k in counter.total})
            matrix = np.full((len(taps), len(cases)), np.nan)
            with open(os.path.join(self.out_dir, f"bridge_asr_{domain}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["bridge_z0_factor", "bridge_r_per_m", "axle_tap", "total", "success", "asr"])
                for (case, tap), total in sorted(counter.total.items()):
                    matrix[tap, cases.index(case)] = counter.asr((case, tap))
                    w.writerow([case[0], case[1], tap, total, counter.success[(case, tap)], f"{counter.asr((case, tap)):.6f}"])
            by_freq = self.bridge_by_freq[domain]
            freqs = sorted({k[1] for k in by_freq.total})
            if len(freqs) > 1:
                series = [(f"{c[0]:g}x Z0, {c[1] * 1000:g} mΩ/m", [by_freq.asr((c, fq)) for fq in freqs]) for c in cases]
                self.lines_figure(series, freqs, f"bridge_asr_by_frequency_{domain}", "sensing frequency [Hz]", "attack success rate", "bridge cable")
            by_detune = self.bridge_by_detune[domain]
            with open(os.path.join(self.out_dir, f"bridge_asr_by_compensation_{domain}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["bridge_z0_factor", "bridge_r_per_m", "c_comp_detune", "total", "success", "asr"])
                for (case, dc), total in sorted(by_detune.total.items()):
                    w.writerow([case[0], case[1], dc, total, by_detune.success[(case, dc)], f"{by_detune.asr((case, dc)):.6f}"])
            with open(os.path.join(self.out_dir, f"bridge_asr_by_frequency_{domain}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["bridge_z0_factor", "bridge_r_per_m", "freq_hz", "total", "success", "asr"])
                for (case, freq), total in sorted(by_freq.total.items()):
                    w.writerow([case[0], case[1], freq, total, by_freq.success[(case, freq)], f"{by_freq.asr((case, freq)):.6f}"])
            self.summary[f"bridge_{domain}"].update(
                asr_overall=counter.overall(),
                asr_by_case={f"z0x{c[0]:g}_r{c[1]:g}": float(np.nanmean(matrix[:, i])) for i, c in enumerate(cases)},
            )
            by_r = self.bridge_by_r[domain]
            r_values = sorted({k[0] for k in by_r.total})
            matrix_r = np.full((len(taps), len(r_values)), np.nan)
            for (r, tap), total in by_r.total.items():
                matrix_r[tap, r_values.index(r)] = by_r.asr((r, tap))
            self.heatmap(matrix_r, r_values, taps, f"bridge_asr_{domain}", "cable resistance [Ω/m]", "axle tap", log_x=len(r_values) > 1)
            r_max = self.bridge_r_max[domain]
            with open(os.path.join(self.out_dir, f"bridge_r_max_{domain}.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(INSTALLATION_KEY + ["bridge_z0_factor", "max_successful_r_per_m"])
                for key, factor, r in r_max:
                    w.writerow(list(key) + [factor, f"{r:g}"])
            top = max(r_values) if r_values else 0.0
            for factor in sorted({x[1] for x in r_max}):
                vals = [x[2] for x in r_max if x[1] == factor]
                attacked = [v for v in vals if v > 0.0]
                bounded = [v for v in attacked if v < top]
                self.summary[f"bridge_{domain}"][f"z0x{factor:g}_share_never_successful"] = 1.0 - len(attacked) / len(vals) if vals else math.nan
                self.summary[f"bridge_{domain}"][f"z0x{factor:g}_share_bounded"] = len(bounded) / len(attacked) if attacked else math.nan
                self.summary[f"bridge_{domain}"][f"z0x{factor:g}_median_max_r_per_m"] = float(np.median(bounded)) if bounded else math.nan
                self.summary[f"bridge_{domain}"][f"z0x{factor:g}_max_max_r_per_m"] = float(max(bounded)) if bounded else math.nan

    def pooled(self, counters):
        out = Counter2D()
        for counter in counters:
            for key, total in counter.total.items():
                out.total[key] += total
                out.success[key] += counter.success[key]
        return out

    def write_all_systems(self):
        taps = list(range(C.N_TAPS))
        domains = ("af", "dc")
        by_adv = self.pooled([self.signal[d + "_adv"] for d in domains if d + "_adv" in self.signal])
        if by_adv.total:
            with open(os.path.join(self.out_dir, "signal_asr_by_adversary_all.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["v_adv_detune", "source_tap", "axle_tap", "total", "success", "asr"])
                for key, total in sorted(by_adv.total.items()):
                    w.writerow([f"{key[0]:g}", key[1], key[2], total, by_adv.success[key], f"{by_adv.asr(key):.6f}"])
            self.summary["signal_all"] = {"scenarios": sum(by_adv.total.values()), "asr_overall": by_adv.overall()}
            levels = [dv for dv in sorted({k[0] for k in by_adv.total}) if dv in STACK_LEVELS]
            slices = []
            for dv in levels:
                m = np.full((len(taps), len(taps)), np.nan)
                for src in taps:
                    for ax in taps:
                        m[ax, src] = by_adv.asr((dv, src, ax))
                slices.append(m)
            self.signal_stack(levels, slices, "signal_asr_stack_all")
        counter = self.pooled([self.impedance[d] for d in domains if d in self.impedance])
        if counter.total:
            r_values = sorted({k[1] for k in counter.total})
            with open(os.path.join(self.out_dir, "impedance_asr_all.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["inj_tap", "r_inj_ohm", "total", "success", "asr"])
                for (tap, r), total in sorted(counter.total.items()):
                    w.writerow([tap, r, total, counter.success[(tap, r)], f"{counter.asr((tap, r)):.6f}"])
            self.summary["impedance_all"] = {
                "scenarios": sum(counter.total.values()),
                "asr_overall": counter.overall(),
                "asr_by_r_inj": {str(r): float(np.mean([counter.asr((t, r)) for t in taps if (t, r) in counter.total])) for r in r_values},
            }
            series = [(f"{r:g} Ω", [counter.asr((t, r)) for t in taps]) for r in r_values]
            self.lines_figure(series, taps, "impedance_asr_all", "injection tap", "attack success rate", "R_inj")
        by_r = self.pooled([self.bridge_by_r[d] for d in domains if d in self.bridge_by_r])
        if by_r.total:
            r_values = sorted({k[0] for k in by_r.total})
            matrix_r = np.full((len(taps), len(r_values)), np.nan)
            with open(os.path.join(self.out_dir, "bridge_asr_by_resistance_all.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["bridge_r_per_m", "axle_tap", "total", "success", "asr"])
                for (r, tap), total in sorted(by_r.total.items()):
                    matrix_r[tap, r_values.index(r)] = by_r.asr((r, tap))
                    w.writerow([r, tap, total, by_r.success[(r, tap)], f"{by_r.asr((r, tap)):.6f}"])
            self.summary["bridge_all"] = {
                "scenarios": sum(by_r.total.values()),
                "asr_overall": by_r.overall(),
                "asr_by_r_per_m": {f"{r:g}": sum(by_r.success[(r, t)] for t in taps) / sum(by_r.total[(r, t)] for t in taps) for r in r_values},
            }
            self.heatmap(matrix_r, r_values, taps, "bridge_asr_all", "cable resistance [Ω/m]", "axle tap", log_x=len(r_values) > 1)

    def write_paper_data(self):
        paper = os.path.join(self.out_dir, "paper")
        os.makedirs(paper, exist_ok=True)
        taps = list(range(C.N_TAPS))
        counter = self.signal.get("af")
        if counter:
            with open(os.path.join(paper, "signal_asr.dat"), "w") as f:
                f.write("source_tap axle_tap asr\n")
                for ax in taps:
                    for src in taps:
                        f.write(f"{src} {ax} {counter.asr((src, ax)):.6f}\n")
        by_adv = self.signal.get("af_adv")
        if by_adv:
            with open(os.path.join(paper, "signal_asr_by_adversary.dat"), "w") as f:
                f.write("v_adv_detune source_tap axle_tap asr\n")
                for dv in sorted({k[0] for k in by_adv.total}):
                    for ax in taps:
                        for src in taps:
                            f.write(f"{dv:g} {src} {ax} {by_adv.asr((dv, src, ax)):.6f}\n")
        counter = self.impedance.get("af")
        if counter:
            with open(os.path.join(paper, "impedance_asr.dat"), "w") as f:
                f.write("inj_tap r_inj asr\n")
                for r in sorted({k[1] for k in counter.total}):
                    for tap in taps:
                        f.write(f"{tap} {r:g} {counter.asr((tap, r)):.6f}\n")
        counter = self.bridge.get("af")
        if counter:
            cases = sorted({k[0] for k in counter.total})
            with open(os.path.join(paper, "bridge_asr.dat"), "w") as f:
                f.write("case_index bridge_z0_factor bridge_r_per_m axle_tap asr\n")
                for ax in taps:
                    for i, case in enumerate(cases):
                        f.write(f"{i} {case[0]:g} {case[1]:g} {ax} {counter.asr((case, ax)):.6f}\n")

    def write_detection(self):
        af = np.array(self.deltas["af"], dtype=float).reshape(-1, 3)
        dc = np.array(self.deltas["dc"], dtype=float).reshape(-1, 3)
        n_af, n_dc = len(af), len(dc)
        n = n_af + n_dc
        if n == 0:
            return
        np.savez_compressed(os.path.join(self.out_dir, "detection_deltas.npz"), af=af, dc=dc, af_case=np.array(self.delta_case["af"]), dc_case=np.array(self.delta_case["dc"]))
        dz = np.concatenate([af[:, 0], dc[:, 0]])
        dh = np.concatenate([af[:, 1], dc[:, 1]])
        dphi = af[:, 2]
        rows = []
        for eps in TOLERANCE_GRID:
            det_z = float(np.mean(dz > eps))
            det_h = float(np.mean(dh > eps))
            det_phi = float(np.mean(dphi > eps * 100.0)) if n_af else math.nan
            evade_af = np.sum((af[:, 0] <= eps) & (af[:, 1] <= eps) & (af[:, 2] <= eps * 100.0)) if n_af else 0
            evade_dc = np.sum((dc[:, 0] <= eps) & (dc[:, 1] <= eps)) if n_dc else 0
            evaders = int(evade_af + evade_dc)
            rows.append((eps * 100.0, 100.0 * det_z, 100.0 * det_h, 100.0 * det_phi, 100.0 * (1.0 - evaders / n), evaders))
        with open(os.path.join(self.out_dir, "detection_curves.dat"), "w") as f:
            f.write("eps dz dH dphi comb evaders\n")
            for r in rows:
                f.write("%.6g %.6f %.6f %.6f %.6f %d\n" % r)
        with open(os.path.join(self.out_dir, "detection_table.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["eps_percent_or_deg", "delta_z_percent", "delta_h_percent", "delta_phi_percent", "combined_percent", "evaders"])
            for r in rows:
                if any(abs(r[0] - t * 100.0) < 1e-9 for t in TOLERANCES):
                    w.writerow(["%.6g" % r[0]] + ["%.4f" % v for v in r[1:5]] + [r[5]])
        self.summary["detection"] = {
            "successful_attacks": n,
            "successful_attacks_af": n_af,
            "successful_attacks_dc": n_dc,
            "attacks_with_delta_z_zero": int(np.sum(dz == 0.0)),
            "attacks_with_delta_h_zero": int(np.sum(dh == 0.0)),
            "dc_min_delta_z_percent": float(100.0 * dc[:, 0].min()) if n_dc else math.nan,
            "combined_detection_percent": {("%.6g" % (r[0])): r[4] for r in rows if any(abs(r[0] - t * 100.0) < 1e-9 for t in TOLERANCES)},
        }
        self.plot_detection(rows)

    def plot_detection(self, rows):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        eps = [r[0] for r in rows]
        fig, ax = plt.subplots(figsize=(6, 3.5))
        ax.semilogx(eps, [r[1] for r in rows], "--", color="#0065bd", label="δ_Z only")
        ax.semilogx(eps, [r[2] for r in rows], ":", color="#00883A", label="δ_H only")
        ax.semilogx(eps, [r[3] for r in rows], "-.", color="#EBB900", label="δ_φ only (AF)")
        ax.semilogx(eps, [r[4] for r in rows], "-", color="#EC0001", linewidth=2, label="combined rule")
        ax.set_xlabel("tolerance ε [%] (δ_φ: [°])")
        ax.set_ylabel("detected attacks [%]")
        ax.set_ylim(min(70.0, min(r[2] for r in rows) - 2.0), 100.5)
        ax.grid(True, which="both", linestyle=":", alpha=0.5)
        ax.legend(loc="lower left")
        fig.tight_layout()
        fig.savefig(os.path.join(self.out_dir, "figures", "detection_curves.png"), dpi=300)
        plt.close(fig)


def edges(values, log):
    v = np.asarray(values, dtype=float)
    if log:
        v = np.log10(v)
    if v.size == 1:
        e = np.array([v[0] - 0.5, v[0] + 0.5])
    else:
        d = np.diff(v)
        e = np.concatenate([[v[0] - d[0] / 2.0], v[:-1] + d / 2.0, [v[-1] + d[-1] / 2.0]])
    return 10 ** e if log else e


def main():
    parser = argparse.ArgumentParser(prog="evaluate")
    parser.add_argument("--results", default=os.environ.get("CRYPTC_RESULTS", "/results"))
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    out = args.out or os.path.join(args.results, "evaluation")
    Evaluation(args.results, out).run()


if __name__ == "__main__":
    main()
