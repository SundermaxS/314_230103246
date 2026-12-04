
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
from array import array
from pathlib import Path

try:
    import resource
except ImportError:
    resource = None


WORKERS = [1, 2, 4, 8]
TRIALS = 2
TARGET_SECONDS = 150
PILOT_SECONDS = 2
PASSES = 40

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "task2.jsonl"
M1_FILE = BASE_DIR / "task2_m1.json"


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


def create_buffer(size, seed):
    rng = random.Random(seed)

    buffer = array(
        "Q",
        (rng.getrandbits(64) for _ in range(size))
    )

    return buffer


def memory_kernel(buffer, seed):
    size = len(buffer)

    if size == 0:
        return 0

    rng = random.Random(seed)

    # Generate a deterministic pseudo-random stride.
    stride = rng.randrange(1, size + 1)

    while math_gcd(stride, size) != 1:
        stride = (stride % size) + 1

    offset = rng.randrange(size)

    checksum = 0

    for pass_number in range(PASSES):
        index = offset

        for _ in range(size):
            value = buffer[index]

            value = (
                value + (pass_number + 1)
            ) & 0xFFFFFFFFFFFFFFFF

            buffer[index] = value
            checksum ^= value

            index = (index + stride) % size

        offset = (offset + 1) % size

    return checksum


def math_gcd(a, b):
    while b:
        a, b = b, a % b

    return a


def memory_worker(args):
    worker_id, elements = args

    seed = get_seed(worker_id)

    metrics_before = get_metrics()
    start_ns = time.perf_counter_ns()

    buffer = create_buffer(elements, seed)

    setup_ns = time.perf_counter_ns() - start_ns

    kernel_start = time.perf_counter_ns()

    checksum = memory_kernel(
        buffer,
        seed
    )

    kernel_ns = time.perf_counter_ns() - kernel_start

    metrics_after = get_metrics()

    result = {
        "worker_id": worker_id,
        "pid": os.getpid(),
        "elements": elements,
        "memory_bytes": len(buffer) * buffer.itemsize,
        "seed_sha256": hashlib.sha256(
            str(seed).encode()
        ).hexdigest(),
        "setup_ns": setup_ns,
        "kernel_ns": kernel_ns,
        "checksum": checksum,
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

    return result


def calibrate():
    print("\n=== TASK 2 CALIBRATION ===")

    elements = 100_000
    target = TARGET_SECONDS

    while True:
        print(f"\nTesting {elements:,} elements")

        start = time.perf_counter_ns()

        buffer = create_buffer(
            elements,
            get_seed(0)
        )

        memory_kernel(
            buffer,
            get_seed(0)
        )

        elapsed = (
            time.perf_counter_ns() - start
        ) / 1_000_000_000

        print(f"Execution time: {elapsed:.2f}s")

        if 140 <= elapsed <= 160:
            break

        if elapsed <= 0:
            elements *= 2
        else:
            elements = max(
                1,
                int(elements * target / elapsed)
            )

    M1_FILE.write_text(
        json.dumps({
            "M1": elements,
            "calibration_seconds": elapsed,
            "passes": PASSES
        }, indent=4),
        encoding="utf-8"
    )

    print(f"\nCalibration successful: M1={elements:,}")

    return elements


def calculate_digest(results):
    values = sorted(
        (
            r["worker_id"],
            r["checksum"],
            r["elements"]
        )
        for r in results
    )

    return hashlib.sha256(
        json.dumps(values).encode()
    ).hexdigest()


def run_trial(p, m1, trial):
    print(
        f"\nWorkers={p} | Trial={trial} | "
        f"Elements per worker={m1:,}"
    )

    parent_before = get_metrics()

    setup_start = time.perf_counter_ns()

    executor = concurrent.futures.ProcessPoolExecutor(
        max_workers=p
    )

    tasks = [
        (worker_id, m1)
        for worker_id in range(p)
    ]

    setup_ns = time.perf_counter_ns() - setup_start

    parallel_start = time.perf_counter_ns()

    try:
        futures = [
            executor.submit(memory_worker, task)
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

    total_checksum = 0

    for result in results:
        total_checksum ^= result["checksum"]

    digest = calculate_digest(results)

    reduce_ns = time.perf_counter_ns() - reduce_start

    total_ns = setup_ns + parallel_ns + reduce_ns

    total_seconds = total_ns / 1_000_000_000

    total_memory = sum(
        result["memory_bytes"]
        for result in results
    )

    parent_after = get_metrics()

    record = {
        "task": 2,
        "worker_count": p,
        "trial": trial,
        "M1": m1,
        "total_elements": p * m1,
        "total_memory_bytes": total_memory,
        "parent_pid": os.getpid(),
        "worker_pids": [
            result["pid"]
            for result in results
        ],
        "Tsetup_ns": setup_ns,
        "Tparallel_ns": parallel_ns,
        "Treduce_ns": reduce_ns,
        "total_time_ns": total_ns,
        "total_checksum": total_checksum,
        "sha256": digest,
        "parent_metrics_before": parent_before,
        "parent_metrics_after": parent_after,
        "workers": results
    }

    LOG_DIR.mkdir(exist_ok=True)

    with LOG_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")

    print(f"Execution time: {total_seconds:.2f}s")
    print(f"Total memory: {total_memory / (1024 ** 2):.2f} MB")
    print(f"SHA-256: {digest}")

    return total_seconds


def run_experiment(m1):
    print("\n=== TASK 2 MEMORY BANDWIDTH EXPERIMENT ===")

    for p in WORKERS:
        times = []

        for trial in range(1, TRIALS + 1):
            elapsed = run_trial(
                p=p,
                m1=m1,
                trial=trial
            )

            times.append(elapsed)

        print(
            f"\nP={p} | "
            f"Average={statistics.mean(times):.2f}s | "
            f"StdDev={statistics.stdev(times):.2f}s"
        )

    print("\n=== TASK 2 COMPLETED ===")
    print(f"Results saved to: {LOG_FILE}")


def main():
    import argparse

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
        if not M1_FILE.exists():
            raise FileNotFoundError(
                "Run --calibrate before --run"
            )

        config = json.loads(
            M1_FILE.read_text(encoding="utf-8")
        )

        run_experiment(config["M1"])


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
