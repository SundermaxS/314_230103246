import hashlib
import json
import os
import time
from pathlib import Path

try:
    import resource
except ImportError:
    resource = None

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)


def digest(value):
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    else:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def get_context_switches():
    if resource is not None:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        return usage.ru_nvcsw, usage.ru_nivcsw
    return None, None


def telemetry_start():
    voluntary, involuntary = get_context_switches()
    return {
        "pid": os.getpid(),
        "wall_start_ns": time.perf_counter_ns(),
        "cpu_start_ns": time.process_time_ns(),
        "voluntary_cs_start": voluntary,
        "involuntary_cs_start": involuntary,
    }


def telemetry_finish(start, task, mode, workers, elapsed, output_hash,
                     worker_pids=None, extra=None):
    voluntary, involuntary = get_context_switches()

    voluntary_delta = None
    involuntary_delta = None
    if voluntary is not None and start["voluntary_cs_start"] is not None:
        voluntary_delta = voluntary - start["voluntary_cs_start"]
    if involuntary is not None and start["involuntary_cs_start"] is not None:
        involuntary_delta = involuntary - start["involuntary_cs_start"]

    row = {
        "task": task,
        "mode": mode,
        "workers": workers,
        "pid": start["pid"],
        "worker_pids": sorted(set(worker_pids or [])),
        "wall_start_ns": start["wall_start_ns"],
        "wall_end_ns": time.perf_counter_ns(),
        "process_cpu_ns": time.process_time_ns() - start["cpu_start_ns"],
        "elapsed_seconds": elapsed,
        "voluntary_context_switches": voluntary_delta,
        "involuntary_context_switches": involuntary_delta,
        "sha256": output_hash,
        "timestamp_unix_ns": time.time_ns(),
    }
    if extra:
        row.update(extra)
    return row


def append_log(filename, row):
    path = LOG_DIR / filename
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, sort_keys=True) + "\\n")


def karp_flatt(t1, tp, p):
    if p <= 1 or t1 <= 0 or tp <= 0:
        return None
    return (p * tp - t1) / (t1 * (p - 1))


def report(task, mode, p, elapsed, baseline, output_hash):
    speedup = baseline / elapsed if elapsed > 0 else 0.0
    efficiency = speedup / p
    e = karp_flatt(baseline, elapsed, p)
    print(
        f"{task:8s} {mode:12s} p={p:<2d} "
        f"T={elapsed:8.4f}s S={speedup:7.3f} "
        f"E={efficiency:7.3f} "
        f"e={e if e is not None else 'N/A'} "
        f"SHA256={output_hash[:12]}"
    )
