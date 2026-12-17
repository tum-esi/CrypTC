import json
import os
import time
from collections import deque
from datetime import datetime, timedelta, timezone


def _hms(seconds):
    if seconds is None or seconds != seconds or seconds < 0:
        return "--:--:--"
    return str(timedelta(seconds=int(seconds)))


class Progress:
    def __init__(self, sweep, total, already_done, status_path, remaining_after_this, interval_s):
        self.sweep = sweep
        self.total = total
        self.start_done = already_done
        self.done = already_done
        self.failed = 0
        self.status_path = status_path
        self.remaining_after_this = remaining_after_this
        self.interval_s = interval_s
        self.t0 = time.monotonic()
        self.last_report = 0.0
        self.window = deque()

    def rate(self):
        now = time.monotonic()
        self.window.append((now, self.done))
        while len(self.window) > 2 and now - self.window[0][0] > 120.0:
            self.window.popleft()
        t_first, d_first = self.window[0]
        if now - t_first < 1.0:
            return None
        return (self.done - d_first) / (now - t_first)

    def update(self, ok):
        self.done += 1
        if not ok:
            self.failed += 1
        now = time.monotonic()
        if now - self.last_report >= self.interval_s or self.done == self.total:
            self.last_report = now
            self.report()

    def add(self, done, failed):
        self.done += done
        self.failed += failed
        now = time.monotonic()
        if now - self.last_report >= self.interval_s or self.done == self.total:
            self.last_report = now
            self.report()

    def snapshot(self):
        rate = self.rate()
        elapsed = time.monotonic() - self.t0
        remaining = self.total - self.done
        eta_sweep = remaining / rate if rate else None
        eta_all = (remaining + self.remaining_after_this) / rate if rate else None
        finish = None
        if eta_all is not None:
            finish = (datetime.now(timezone.utc) + timedelta(seconds=eta_all)).isoformat(timespec="seconds")
        return {
            "sweep": self.sweep,
            "done": self.done,
            "total": self.total,
            "failed": self.failed,
            "percent": 100.0 * self.done / self.total if self.total else 100.0,
            "rate_per_s": rate,
            "elapsed_s": elapsed,
            "eta_sweep_s": eta_sweep,
            "remaining_tasks_after_this_sweep": self.remaining_after_this,
            "eta_all_s": eta_all,
            "estimated_finish_utc": finish,
            "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

    def report(self):
        s = self.snapshot()
        rate = f"{s['rate_per_s']:.1f}/s" if s["rate_per_s"] else "measuring"
        print(
            f"[{s['sweep']}] {s['done']:,}/{s['total']:,} ({s['percent']:.2f}%) | {rate} | "
            f"failed {s['failed']:,} | elapsed {_hms(s['elapsed_s'])} | "
            f"ETA sweep {_hms(s['eta_sweep_s'])} | ETA all {_hms(s['eta_all_s'])} | finish {s['estimated_finish_utc'] or '--'}",
            flush=True,
        )
        tmp = self.status_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(s, f, indent=2)
        os.replace(tmp, self.status_path)
