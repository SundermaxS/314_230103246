
import argparse
import concurrent.futures
import ctypes
import getpass
import hashlib
import json
import multiprocessing
import os
import platform
import random
import statistics
import sys
import time
from pathlib import Path

try:
    import resource
except ImportError:
    resource = None


# QUICK TESTING CONFIGURATION
WORKERS = [1, 2, 4, 8]
TRIALS = 2
TARGET_SECONDS = 5
PILOT_SECONDS = 1
CANDIDATES_PER_WORKER = 1_000

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "task3.jsonl"
K1_FILE = BASE_DIR / "task3_k1.json"


def get_seed(worker_id):
    identity = (
        f"{platform.node()}:"
        f"{getpass.getuser()}:"
        f"{worker_id}"
    )

    digest = hashlib.sha256(identity.encode()).hexdigest()
    return int(digest, 16)


def get_windows_metrics():
    class FILETIME(ctypes.Structure):
        _fields_ = [
            ("low", ctypes.c_ulong),
            ("high", ctypes.c_ulong)
        ]

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t)
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)

    handle = kernel32.GetCurrentProcess()

    creation = FILETIME()
    exit_time = FILETIME()
    kernel_time = FILETIME()
    user_time = FILETIME()

    kernel32.GetProcessTimes(
        handle,
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel_time),
        ctypes.byref(user_time)
    )

    def filetime_value(ft):
        return (ft.high << 32) | ft.low

    memory = PROCESS_MEMORY_COUNTERS()
    memory.cb = ctypes.sizeof(memory)

    psapi.GetProcessMemoryInfo(
        handle,
        ctypes.byref(memory),
        memory.cb
    )

    return {
        "cpu_user_seconds": filetime_value(user_time) / 10_000_000,
        "cpu_system_seconds": filetime_value(kernel_time) / 10_000_000,
        "peak_rss_bytes": memory.PeakWorkingSetSize
    }


def get_metrics():
    if resource is not None:
        usage = resource.getrusage(resource.RUSAGE_SELF)

        return {
            "cpu_user_seconds": usage.ru_utime,
            "cpu_system_seconds": usage.ru_stime,
            "peak_rss_bytes": (
                usage.ru_maxrss
                if sys.platform == "darwin"
                else usage.ru_maxrss * 1024
            ),
            "voluntary_context_switches": usage.ru_nvcsw,
            "involuntary_context_switches": usage.ru_nivcsw
        }

    if os.name == "nt":
        metrics = get_windows_metrics()
        metrics["voluntary_context_switches"] = None
        metrics["involuntary_context_switches"] = None
        return metrics

    return {
        "cpu_user_seconds": None,
        "cpu_system_seconds": None,
        "peak_rss_bytes": None,
        "voluntary_context_switches": None,
        "involuntary_context_switches": None
    }


def generate_candidates(args):
    worker_id, count = args

    seed = get_seed(worker_id)
    rng = random.Random(seed)

    metrics_before = get_metrics()
    start_ns = time.perf_counter_ns()

    candidates = []

    for _ in range(count):
        a = rng.getrandbits(64)
        b = rng.getrandbits(64)

        value = hashlib.sha256(
            f"{a}:{b}".encode()
        ).hexdigest()

        candidates.append((
            value,
            a,
            b
        ))

    candidates = sorted(set(candidates))

    elapsed_ns = time.perf_counter_ns() - start_ns
    metrics_after = get_metrics()

    return {
        "worker_id": worker_id,
        "pid": os.getpid(),
        "candidate_count": count,
        "filtered_count": len(candidates),
        "candidates": candidates,
        "elapsed_ns": elapsed_ns,
        "seed_sha256": hashlib.sha256(
            str(seed).encode()
        ).hexdigest(),
        "cpu_user_seconds": (
            metrics_after["cpu_user_seconds"]
            - metrics_before["cpu_user_seconds"]
        ),
        "cpu_system_seconds": (
            metrics_after["cpu_system_seconds"]
            - metrics_before["cpu_system_seconds"]
        ),
        "peak_rss_bytes": metrics_after["peak_rss_bytes"],
        "voluntary_context_switches": (
            metrics_after["voluntary_context_switches"]
        ),
        "involuntary_context_switches": (
            metrics_after["involuntary_context_switches"]
        )
    }


def serial_merge(worker_results):
    combined = []

    for result in worker_results:
        combined.extend(result["candidates"])

    unique_candidates = list(set(combined))
    unique_candidates.sort()

    correlation = 0

    for index in range(1, len(unique_candidates)):
        previous = unique_candidates[index - 1][0]
        current = unique_candidates[index][0]

        if previous[:8] == current[:8]:
            correlation += 1

    return {
        "unique_count": len(unique_candidates),
        "correlation_count": correlation,
        "candidates": unique_candidates
    }


def calibrate():
    print("\n=== TASK 3 QUICK CALIBRATION ===")

    count = CANDIDATES_PER_WORKER

    while True:
        print(f"\nTesting {count:,} candidates")

        start = time.perf_counter_ns()

        result = generate_candidates((0, count))

        elapsed = (
            time.perf_counter_ns() - start
        ) / 1_000_000_000

        print(
            f"Execution time: {elapsed:.2f}s | "
            f"Filtered: {result['filtered_count']:,}"
        )

        if TARGET_SECONDS - 1 <= elapsed <= TARGET_SECONDS + 1:
            break

        if elapsed <= 0:
            count *= 2
        else:
            count = max(
                1,
                int(count * TARGET_SECONDS / elapsed)
            )

    K1_FILE.write_text(
        json.dumps({
            "K1": count,
            "calibration_seconds": elapsed
        }, indent=4),
        encoding="utf-8"
    )

    print(f"\nCalibration successful: K1={count:,}")

    return count


def calculate_digest(merged):
    content = json.dumps(
        merged,
        sort_keys=True
    ).encode()

    return hashlib.sha256(content).hexdigest()


def run_trial(p, k1, trial, baseline=None):
    print(
        f"\nWorkers={p} | Trial={trial} | "
        f"Candidates per worker={k1:,}"
    )

    parent_before = get_metrics()

    setup_start = time.perf_counter_ns()

    executor = concurrent.futures.ProcessPoolExecutor(
        max_workers=p
    )

    tasks = [
        (worker_id, k1)
        for worker_id in range(p)
    ]

    setup_ns = time.perf_counter_ns() - setup_start

    parallel_start = time.perf_counter_ns()

    try:
        futures = [
            executor.submit(generate_candidates, task)
            for task in tasks
        ]

        worker_results = [
            future.result()
            for future in futures
        ]

    finally:
        executor.shutdown(wait=True)

    parallel_ns = (
        time.perf_counter_ns() - parallel_start
    )

    reduce_start = time.perf_counter_ns()

    merged = serial_merge(worker_results)

    digest = calculate_digest(
        merged["candidates"]
    )

    reduce_ns = time.perf_counter_ns() - reduce_start

    total_ns = setup_ns + parallel_ns + reduce_ns
    total_seconds = total_ns / 1_000_000_000

    serial_seconds = (
        setup_ns + reduce_ns
    ) / 1_000_000_000

    alpha = serial_seconds / total_seconds

    weak_efficiency = (
        baseline / total_seconds
        if baseline is not None
        else 1.0
    )

    scaled_speedup = (
        p - alpha * (p - 1)
    )

    parent_after = get_metrics()

    record = {
        "task": 3,
        "worker_count": p,
        "trial": trial,
        "K1": k1,
        "total_candidates": p * k1,
        "parent_pid": os.getpid(),
        "worker_pids": [
            result["pid"]
            for result in worker_results
        ],
        "Tsetup_ns": setup_ns,
        "Tparallel_ns": parallel_ns,
        "Treduce_ns": reduce_ns,
        "total_time_ns": total_ns,
        "alpha_p": alpha,
        "Eweak": weak_efficiency,
        "Sscaled": scaled_speedup,
        "unique_count": merged["unique_count"],
        "correlation_count": merged["correlation_count"],
        "sha256": digest,
        "parent_metrics_before": parent_before,
        "parent_metrics_after": parent_after,
        "workers": [
            {
                key: value
                for key, value in result.items()
                if key != "candidates"
            }
            for result in worker_results
        ]
    }

    LOG_DIR.mkdir(exist_ok=True)

    with LOG_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")

    print(f"Execution time: {total_seconds:.2f}s")
    print(f"Parallel time: {parallel_ns / 1e9:.2f}s")
    print(f"Reduction time: {reduce_ns / 1e9:.2f}s")
    print(f"Serial fraction: {alpha:.4f}")
    print(f"Weak efficiency: {weak_efficiency:.4f}")
    print(f"Scaled speedup: {scaled_speedup:.4f}")
    print(f"Unique candidates: {merged['unique_count']:,}")
    print(f"SHA-256: {digest}")

    return total_seconds


def run_experiment(k1):
    print("\n=== TASK 3 SERIAL AGGREGATION EXPERIMENT ===")

    baseline = None

    for p in WORKERS:
        times = []

        for trial in range(1, TRIALS + 1):
            elapsed = run_trial(
                p=p,
                k1=k1,
                trial=trial,
                baseline=baseline
            )

            times.append(elapsed)

            if p == 1 and trial == 1:
                baseline = elapsed

        print(
            f"\nP={p} | "
            f"Average={statistics.mean(times):.2f}s | "
            f"StdDev={statistics.stdev(times):.2f}s"
        )

    print("\n=== TASK 3 COMPLETED ===")
    print(f"Results saved to: {LOG_FILE}")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--calibrate",
        action="store_true"
    )

    parser.add_argument(
        "--run",
        action="store_true"
    )

    args = parser.parse_args()

    if not args.calibrate and not args.run:
        parser.print_help()
        return

    if args.calibrate:
        calibrate()

    if args.run:
        if not K1_FILE.exists():
            raise FileNotFoundError(
                "Run --calibrate before --run"
            )

        config = json.loads(
            K1_FILE.read_text(encoding="utf-8")
        )

        run_experiment(config["K1"])


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
