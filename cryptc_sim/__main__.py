import argparse
import csv
import itertools
import multiprocessing
import os
import sys
import time

from . import config as C
from .netlist import build_netlist
from .progress import Progress
from .simulate import output_columns, run_task
from .sweeps import PARAM_COLUMNS, task_count, tasks


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.9g}"
    return str(v)


def _row(spec, values, domain):
    n_out = len(output_columns(domain))
    out = values if values is not None else [""] * n_out
    return [_fmt(spec[k]) for k in PARAM_COLUMNS] + [_fmt(v) for v in out]


def _count_rows(path):
    if not os.path.exists(path):
        return 0
    with open(path, "rb+") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - (1 << 20)))
        tail = f.read()
        if not tail.endswith(b"\n"):
            f.truncate(size - (len(tail) - tail.rfind(b"\n") - 1))
            tail = tail[: tail.rfind(b"\n") + 1]
        f.seek(0)
        lines = sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(1 << 24), b""))
    rows = max(lines - 1, 0)
    if rows > 0:
        last_index = int(tail.rstrip(b"\n").rsplit(b"\n", 1)[-1].split(b",", 1)[0])
        if last_index != rows:
            raise RuntimeError(f"{path}: last sim_index {last_index} does not match row count {rows}")
    return rows


def _header(sweep):
    return PARAM_COLUMNS + output_columns(sweep.split("_")[1])


def prepare_sweep(sweep, results_dir):
    out_dir = os.path.join(results_dir, sweep)
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, "simulation_results.csv")
    rows = _count_rows(csv_path)
    if os.path.exists(csv_path) and os.path.getsize(csv_path) > 0:
        with open(csv_path, "rb") as f:
            first = f.readline().rstrip(b"\r\n").decode()
        if first != ",".join(_header(sweep)):
            sys.exit(
                f"{csv_path} was written by a different code version (its columns differ). "
                f"Refusing to mix results: use a fresh results directory or delete {out_dir}."
            )
    return rows


def run_sweep(sweep, results_dir, workers, remaining_after_this, chunksize, batch_size, limit, already, result_timeout):
    domain = sweep.split("_")[1]
    out_dir = os.path.join(results_dir, sweep)
    csv_path = os.path.join(out_dir, "simulation_results.csv")
    fail_path = os.path.join(out_dir, "failures.log")
    status_path = os.path.join(results_dir, "status.json")

    total = task_count(sweep)
    if limit:
        total = min(total, limit)
    print(f"=== {sweep}: {total:,} simulations, {already:,} already present, workers={workers} ===", flush=True)
    if already >= total:
        print(f"[{sweep}] complete, skipping", flush=True)
        return
    write_header = not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0
    progress = Progress(sweep, total, already, status_path, remaining_after_this, C.PROGRESS_INTERVAL_S)
    progress.report()

    stream = itertools.islice(tasks(sweep), already, total)
    ctx = multiprocessing.get_context("spawn")
    with open(csv_path, "a", newline="") as f_csv, open(fail_path, "a") as f_fail, ctx.Pool(workers) as pool:
        writer = csv.writer(f_csv)
        if write_header:
            writer.writerow(_header(sweep))
        expected = already + 1

        def submit():
            batch = list(itertools.islice(stream, batch_size))
            return (batch, pool.map_async(run_task, batch, chunksize)) if batch else None

        upcoming = submit()
        while upcoming is not None:
            batch, pending = upcoming
            upcoming = submit()
            try:
                results = pending.get(timeout=result_timeout)
            except multiprocessing.TimeoutError:
                f_csv.flush()
                f_fail.flush()
                print(
                    f"[{sweep}] batch of {len(batch)} simulations not finished after {result_timeout:g} s "
                    "(a worker process probably died). All rows written so far are complete: "
                    "start the same command again to resume.",
                    file=sys.stderr,
                    flush=True,
                )
                for child in multiprocessing.active_children():
                    child.kill()
                os._exit(1)
            failed = 0
            for spec, (idx, values, error) in zip(batch, results):
                if idx != expected or spec["sim_index"] != idx:
                    raise RuntimeError(f"ordering violated: expected {expected}, got {idx}")
                expected += 1
                writer.writerow(_row(spec, values, domain))
                if error is not None:
                    failed += 1
                    f_fail.write(f"sim_index={idx}\n{error}\n\n")
                    f_fail.flush()
            f_csv.flush()
            progress.add(len(batch), failed)
    print(f"[{sweep}] finished: {progress.done:,} rows, {progress.failed:,} failed", flush=True)


def cmd_run(args):
    sweeps = args.sweeps
    counts = {s: task_count(s) for s in sweeps}
    print("Planned sweeps:", flush=True)
    for s in sweeps:
        print(f"  {s:14s} {counts[s]:>14,}", flush=True)
    print(f"  {'total':14s} {sum(counts.values()):>14,}", flush=True)
    os.makedirs(args.results, exist_ok=True)
    present = {s: prepare_sweep(s, args.results) for s in sweeps}
    t0 = time.monotonic()
    for i, s in enumerate(sweeps):
        remaining = 0
        for x in sweeps[i + 1 :]:
            planned = min(counts[x], args.limit) if args.limit else counts[x]
            remaining += max(0, planned - present[x])
        run_sweep(s, args.results, args.workers, remaining, args.chunksize, args.batch_size, args.limit, present[s], args.result_timeout)
    print(f"All sweeps finished in {time.monotonic() - t0:.0f} s", flush=True)


def cmd_count(args):
    total = 0
    for s in args.sweeps:
        n = task_count(s)
        total += n
        print(f"{s:14s} {n:>14,}")
    print(f"{'total':14s} {total:>14,}")


def cmd_smoke(args):
    for s in args.sweeps:
        first = next(tasks(s))
        for spec in tasks(s):
            if spec["case"] in ("signal", "impedance", "bridge_occupied"):
                first = spec
                break
        idx, values, error = run_task(first)
        status = "OK" if error is None else "FAIL"
        print(f"{s:14s} {status} case={first['case']} " + (f"outputs={values[:4]}" if values else error))
        if args.netlist:
            print(build_netlist(first))


def cmd_evaluate(args):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "evaluation"))
    from evaluate import Evaluation

    Evaluation(args.results, os.path.join(args.results, "evaluation")).run()


def main():
    parser = argparse.ArgumentParser(prog="cryptc_sim")
    parser.add_argument("--sweeps", default=os.environ.get("CRYPTC_SWEEPS", ",".join(C.SWEEPS)))
    parser.add_argument("--results", default=os.environ.get("CRYPTC_RESULTS", "/results"))
    parser.add_argument("--workers", type=int, default=int(os.environ.get("CRYPTC_WORKERS", os.cpu_count() or 1)))
    parser.add_argument("--chunksize", type=int, default=int(os.environ.get("CRYPTC_CHUNKSIZE", 16)))
    parser.add_argument("--batch-size", type=int, default=int(os.environ.get("CRYPTC_BATCH_SIZE", 20000)))
    parser.add_argument("--limit", type=int, default=int(os.environ.get("CRYPTC_LIMIT", 0)))
    parser.add_argument("--result-timeout", type=float, default=float(os.environ.get("CRYPTC_RESULT_TIMEOUT_S", C.RESULT_TIMEOUT_S)))
    parser.add_argument("--netlist", action="store_true")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "count", "smoke", "evaluate"])
    args = parser.parse_args()
    args.sweeps = list(dict.fromkeys(s.strip() for s in args.sweeps.split(",") if s.strip()))
    unknown = [s for s in args.sweeps if s not in C.SWEEPS]
    if unknown:
        sys.exit(f"unknown sweeps {unknown}; valid: {C.SWEEPS}")
    {"run": cmd_run, "count": cmd_count, "smoke": cmd_smoke, "evaluate": cmd_evaluate}[args.command](args)


if __name__ == "__main__":
    main()
