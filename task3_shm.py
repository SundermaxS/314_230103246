
"""Task 3: Zero-copy SharedMemory, double buffering and Barrier synchronization."""

import os
import time
import json
from pathlib import Path
from multiprocessing import Process, Barrier
from multiprocessing.shared_memory import SharedMemory

from common import (
    telemetry_start,
    telemetry_finish,
    append_log,
    digest,
    report
)

STEPS = int(os.environ.get("STENCIL_STEPS", "30"))
SIZE = int(os.environ.get("STENCIL_SIZE", "2400"))


def shm_worker(name_a, name_b, size, lo, hi, steps, barrier):

    a = SharedMemory(name=name_a)
    b = SharedMemory(name=name_b)

    try:
        for step in range(steps):

            # Double buffering
            if step % 2 == 0:
                src = a.buf
                dst = b.buf
            else:
                src = b.buf
                dst = a.buf

            # Calculate assigned section
            for i in range(lo, hi):

                left = src[i - 1] if i > 0 else src[i]
                right = src[i + 1] if i + 1 < size else src[i]

                dst[i] = (
                    left + 2 * src[i] + right
                ) // 4

            # Synchronize all workers before swapping buffers
            barrier.wait()

    finally:
        a.close()
        b.close()


def run_sim(p):

    initial = bytearray(
        (i * 17 + 31) % 256
        for i in range(SIZE)
    )

    a = SharedMemory(create=True, size=SIZE)
    b = SharedMemory(create=True, size=SIZE)

    a.buf[:] = initial
    b.buf[:] = initial

    workers = []
    barrier = Barrier(p)

    try:

        for w in range(p):

            lo = SIZE * w // p
            hi = SIZE * (w + 1) // p

            proc = Process(
                target=shm_worker,
                args=(
                    a.name,
                    b.name,
                    SIZE,
                    lo,
                    hi,
                    STEPS,
                    barrier
                )
            )

            proc.start()
            workers.append(proc)

        # Wait for all workers
        for proc in workers:
            proc.join()

            if proc.exitcode != 0:
                raise RuntimeError(
                    f"Worker {proc.pid} exited with code {proc.exitcode}"
                )

        # Select final buffer
        final_buf = a.buf if STEPS % 2 == 0 else b.buf

        result = bytes(final_buf)

        return result, [proc.pid for proc in workers]

    finally:

        a.close()
        b.close()

        a.unlink()
        b.unlink()


def get_task2_hash():

    task2_log = (
        Path(__file__).resolve().parent
        / "logs"
        / "task2.jsonl"
    )

    if not task2_log.exists():
        print("WARNING: Task 2 log not found.")
        return None

    baseline_hash = None

    with task2_log.open("r", encoding="utf-8") as f:

        for line in f:

            if not line.strip():
                continue

            item = json.loads(line)

            if (
                item.get("task") == "task2"
                and item.get("workers") == 1
            ):
                # Keep the latest p=1 baseline
                baseline_hash = item.get("sha256")

    return baseline_hash


def main():

    baseline = None
    expected = None

    task2_hash = get_task2_hash()

    print("=" * 65)
    print("TASK 3: SHARED MEMORY AND BARRIER")
    print("=" * 65)

    print(f"Grid size: {SIZE}")
    print(f"Simulation steps: {STEPS}")

    if task2_hash:
        print(f"Task 2 baseline hash: {task2_hash[:16]}")

    print("-" * 65)

    for p in (1, 2, 4, 8):

        print(f"\nRunning with {p} worker(s)...")

        start = telemetry_start()

        t0 = time.perf_counter()

        output, pids = run_sim(p)

        elapsed = time.perf_counter() - t0

        h = digest(output)

        # Establish baseline
        if p == 1:

            baseline = elapsed
            expected = h

            if task2_hash is not None and h != task2_hash:

                raise RuntimeError(
                    "Task 3 output does not match Task 2 p=1 SHA-256 hash. "
                    "Check that SIZE and STEPS are identical."
                )

        # Verify parallel output
        elif h != expected:

            raise RuntimeError(
                f"Output mismatch with {p} workers!"
            )

        # Create telemetry record
        row = telemetry_finish(
            start,
            "task3",
            "shared_memory_barrier",
            p,
            elapsed,
            h,
            pids,
            {
                "steps": STEPS,
                "size": SIZE,
                "matches_baseline": h == expected,
                "matches_task2": (
                    h == task2_hash
                    if task2_hash is not None
                    else None
                )
            }
        )

        append_log("task3.jsonl", row)

        # Print Karp-Flatt results
        report(
            "task3",
            "shared_memory",
            p,
            elapsed,
            baseline,
            h
        )

        print("SHA-256:", h)
        print("Worker PIDs:", pids)

    print("\n" + "=" * 65)
    print("TASK 3 COMPLETED SUCCESSFULLY")
    print("All worker configurations produced matching hashes.")
    print("=" * 65)


if __name__ == "__main__":
    main()
