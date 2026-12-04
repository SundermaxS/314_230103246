
import argparse
import concurrent.futures
import ctypes
import getpass
import hashlib
import json
import math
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


WORKERS = [1, 2, 4, 8]
TRIALS = 3
TARGET_SECONDS = 195
PILOT_SECONDS = 2
STEPS = 64

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "task1.jsonl"
N1_FILE = BASE_DIR / "task1_n1.json"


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


def monte_carlo_trajectory(rng):
    x = 0.0
    integral = 0.0

    for _ in range(STEPS):
        x += rng.gauss(0.0, 1.0 / math.sqrt(STEPS))
        integral += x * x / STEPS

    return math.exp(-integral)


def simulate_worker(args):
    worker_id, samples = args

    seed = get_seed(worker_id)
    rng = random.Random(seed)

    start_ns = time.perf_counter_ns()
    metrics_before = get_metrics()

    total = 0.0
    total_squared = 0.0

    for _ in range(samples):
        result = monte_carlo_trajectory(rng)
        total += result
        total_squared += result * result

    elapsed_ns = time.perf_counter_ns() - start_ns
    metrics_after = get_metrics()

    return {
        "worker_id": worker_id,
        "pid": os.getpid(),
        "samples": samples,
        "seed_sha256": hashlib.sha256(
            str(seed).encode()
        ).hexdigest(),
        "sum": total,
        "sum_squared": total_squared,
        "elapsed_ns": elapsed_ns,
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


def calibrate():
    print("\n=== TASK 1 CALIBRATION ===")
    print(f"Target time: {TARGET_SECONDS} seconds")
    print(f"Pilot duration: {PILOT_SECONDS} seconds")

    start_ns = time.perf_counter_ns()

    rng = random.Random(get_seed(0))
    samples = 0

    while (
        time.perf_counter_ns() - start_ns
        < PILOT_SECONDS * 1_000_000_000
    ):
        monte_carlo_trajectory(rng)
        samples += 1

    elapsed = (
        time.perf_counter_ns() - start_ns
    ) / 1_000_000_000

    estimated_n1 = max(
        1,
        int(samples * TARGET_SECONDS / elapsed)
    )

    print(f"Pilot samples: {samples}")
    print(f"Pilot time: {elapsed:.2f} seconds")
    print(f"Estimated N1: {estimated_n1:,}")

    print("\nVerifying calibration...")

    while True:
        start = time.perf_counter_ns()
        rng = random.Random(get_seed(0))

        for _ in range(estimated_n1):
            monte_carlo_trajectory(rng)

        actual = (
            time.perf_counter_ns() - start
        ) / 1_000_000_000

        print(
            f"N1={estimated_n1:,} | "
            f"Time={actual:.2f}s"
        )

        if 180 <= actual <= 210:
            break

        estimated_n1 = max(
            1,
            int(estimated_n1 * TARGET_SECONDS / actual)
        )

    N1_FILE.write_text(
        json.dumps({
            "N1": estimated_n1,
            "calibration_seconds": actual,
            "steps": STEPS
        }, indent=4),
        encoding="utf-8"
    )

    print(f"\nCalibration successful: N1={estimated_n1:,}")
    return estimated_n1


def calculate_digest(results):
    values = sorted(
        (r["worker_id"], r["sum"], r["sum_squared"])
        for r in results
    )

    content = json.dumps(
        values,
        sort_keys=True
    ).encode()

    return hashlib.sha256(content).hexdigest()


def run_trial(p, n1, trial, baseline=None):
    print(
        f"\nWorkers={p} | Trial={trial} | "
        f"Samples per worker={n1:,}"
    )

    setup_start = time.perf_counter_ns()
    parent_before = get_metrics()

    executor = concurrent.futures.ProcessPoolExecutor(
        max_workers=p
    )

    tasks = [
        (worker_id, n1)
        for worker_id in range(p)
    ]

    setup_ns = time.perf_counter_ns() - setup_start

    parallel_start = time.perf_counter_ns()

    try:
        futures = [
            executor.submit(simulate_worker, task)
            for task in tasks
        ]

        results = [
            future.result()
            for future in futures
        ]
    finally:
        executor.shutdown(wait=True)

    parallel_ns = (
        time.perf_counter_ns() - parallel_start
    )

    reduce_start = time.perf_counter_ns()

    total_sum = sum(r["sum"] for r in results)
    total_squared = sum(r["sum_squared"] for r in results)
    total_samples = p * n1

    estimate = total_sum / total_samples

    variance = max(
        0.0,
        total_squared / total_samples - estimate ** 2
    )

    standard_deviation = math.sqrt(variance)

    digest = calculate_digest(results)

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
        "task": 1,
        "worker_count": p,
        "trial": trial,
        "N1": n1,
        "total_samples": total_samples,
        "parent_pid": os.getpid(),
        "worker_pids": [
            r["pid"] for r in results
        ],
        "Tsetup_ns": setup_ns,
        "Tparallel_ns": parallel_ns,
        "Treduce_ns": reduce_ns,
        "total_time_ns": total_ns,
        "T1_baseline_seconds": baseline,
        "alpha_p": alpha,
        "Eweak": weak_efficiency,
        "Sscaled": scaled_speedup,
        "monte_carlo_estimate": estimate,
        "standard_deviation": standard_deviation,
        "sha256": digest,
        "parent_metrics_before": parent_before,
        "parent_metrics_after": parent_after,
        "workers": results
    }

    LOG_DIR.mkdir(exist_ok=True)

    with LOG_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")

    print(f"Execution time: {total_seconds:.2f}s")
    print(f"Serial fraction: {alpha:.4f}")
    print(f"Weak efficiency: {weak_efficiency:.4f}")
    print(f"Scaled speedup: {scaled_speedup:.4f}")
    print(f"SHA-256: {digest}")

    return total_seconds


def run_experiment(n1):
    print("\n=== TASK 1 WEAK SCALING EXPERIMENT ===")

    baseline = None

    for p in WORKERS:
        times = []

        for trial in range(1, TRIALS + 1):
            elapsed = run_trial(
                p=p,
                n1=n1,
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
            if len(times) > 1
            else f"\nP={p} | Average={times[0]:.2f}s"
        )

    print("\n=== TASK 1 COMPLETED ===")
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
        if not N1_FILE.exists():
            raise FileNotFoundError(
                "Run --calibrate before --run"
            )

        config = json.loads(
            N1_FILE.read_text(encoding="utf-8")
        )

        run_experiment(config["N1"])


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
