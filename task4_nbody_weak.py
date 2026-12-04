
import argparse
import hashlib
import json
import math
import multiprocessing as mp
import os
import statistics
import time
from multiprocessing import shared_memory
from pathlib import Path


WORKERS = [1, 2, 4, 8]
TRIALS = 2
TIMESTEPS = 25
DT = 0.01
G = 1.0

TARGET_SECONDS = 5.0
MIN_N1 = 2
MAX_CALIBRATION_ATTEMPTS = 7

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "task4.jsonl"
CONFIG_FILE = BASE_DIR / "task4_n1.json"


def initial_state(n):
    positions = []
    velocities = []

    for i in range(n):
        positions.append([
            math.sin(i * 1.3) * 10.0,
            math.cos(i * 0.7) * 10.0,
            math.sin(i * 0.4) * 5.0
        ])

        velocities.append([
            math.cos(i * 0.2) * 0.01,
            math.sin(i * 0.3) * 0.01,
            math.cos(i * 0.5) * 0.01
        ])

    return positions, velocities


def update_chunk(start, end, positions, velocities):
    n = len(positions)
    result = []

    for i in range(start, end):
        ax = 0.0
        ay = 0.0
        az = 0.0

        xi, yi, zi = positions[i]

        for j in range(n):
            if i == j:
                continue

            dx = positions[j][0] - xi
            dy = positions[j][1] - yi
            dz = positions[j][2] - zi

            distance_sq = dx * dx + dy * dy + dz * dz + 0.01
            inv_distance = 1.0 / math.sqrt(distance_sq)
            factor = G * inv_distance / distance_sq

            ax += dx * factor
            ay += dy * factor
            az += dz * factor

        vx = velocities[i][0] + ax * DT
        vy = velocities[i][1] + ay * DT
        vz = velocities[i][2] + az * DT

        px = xi + vx * DT
        py = yi + vy * DT
        pz = zi + vz * DT

        result.append((i, [px, py, pz], [vx, vy, vz]))

    return result


def run_ipc(n, workers):
    positions, velocities = initial_state(n)

    start_time = time.perf_counter()

    with mp.Pool(processes=workers) as pool:
        for _ in range(TIMESTEPS):
            chunk_size = math.ceil(n / workers)

            tasks = []

            for worker_id in range(workers):
                start = worker_id * chunk_size
                end = min(start + chunk_size, n)

                if start < end:
                    tasks.append((
                        start,
                        end,
                        positions,
                        velocities
                    ))

            results = pool.map(
                ipc_worker,
                tasks
            )

            new_positions = [None] * n
            new_velocities = [None] * n

            for chunk in results:
                for index, position, velocity in chunk:
                    new_positions[index] = position
                    new_velocities[index] = velocity

            positions = new_positions
            velocities = new_velocities

    elapsed = time.perf_counter() - start_time

    return positions, velocities, elapsed


def ipc_worker(task):
    start, end, positions, velocities = task

    return update_chunk(
        start,
        end,
        positions,
        velocities
    )

_SHARED = {}


def shared_worker_init(
    position_name,
    velocity_name,
    barrier,
    n
):
    global _SHARED

    position_shm = shared_memory.SharedMemory(
        name=position_name
    )

    velocity_shm = shared_memory.SharedMemory(
        name=velocity_name
    )

    import ctypes

    position_array = (
        ctypes.c_double * (n * 3)
    ).from_buffer(position_shm.buf)

    velocity_array = (
        ctypes.c_double * (n * 3)
    ).from_buffer(velocity_shm.buf)

    _SHARED = {
        "position_shm": position_shm,
        "velocity_shm": velocity_shm,
        "positions": position_array,
        "velocities": velocity_array,
        "barrier": barrier,
        "n": n
    }


def shared_worker(args):
    worker_id, workers = args

    data = _SHARED

    positions = data["positions"]
    velocities = data["velocities"]
    barrier = data["barrier"]
    n = data["n"]

    chunk_size = math.ceil(n / workers)

    start = worker_id * chunk_size
    end = min(start + chunk_size, n)

    if start >= end:
        return os.getpid()

    for _ in range(TIMESTEPS):

        barrier.wait()

        updates = []

        for i in range(start, end):
            ax = 0.0
            ay = 0.0
            az = 0.0

            xi = positions[i * 3]
            yi = positions[i * 3 + 1]
            zi = positions[i * 3 + 2]

            for j in range(n):
                if i == j:
                    continue

                dx = positions[j * 3] - xi
                dy = positions[j * 3 + 1] - yi
                dz = positions[j * 3 + 2] - zi

                distance_sq = (
                    dx * dx + dy * dy + dz * dz + 0.01
                )

                inv_distance = 1.0 / math.sqrt(distance_sq)
                factor = G * inv_distance / distance_sq

                ax += dx * factor
                ay += dy * factor
                az += dz * factor

            vx = velocities[i * 3] + ax * DT
            vy = velocities[i * 3 + 1] + ay * DT
            vz = velocities[i * 3 + 2] + az * DT

            px = xi + vx * DT
            py = yi + vy * DT
            pz = zi + vz * DT

            updates.append((
                i,
                px, py, pz,
                vx, vy, vz
            ))

        barrier.wait()

        for item in updates:
            i = item[0]

            positions[i * 3] = item[1]
            positions[i * 3 + 1] = item[2]
            positions[i * 3 + 2] = item[3]

            velocities[i * 3] = item[4]
            velocities[i * 3 + 1] = item[5]
            velocities[i * 3 + 2] = item[6]

        barrier.wait()

    return os.getpid()



def run_shared(n, workers):
    positions, velocities = initial_state(n)

    position_shm = shared_memory.SharedMemory(
        create=True,
        size=n * 3 * 8
    )

    velocity_shm = shared_memory.SharedMemory(
        create=True,
        size=n * 3 * 8
    )

    import ctypes

    position_array = (
        ctypes.c_double * (n * 3)
    ).from_buffer(position_shm.buf)

    velocity_array = (
        ctypes.c_double * (n * 3)
    ).from_buffer(velocity_shm.buf)

    for i in range(n):
        for axis in range(3):
            position_array[i * 3 + axis] = positions[i][axis]
            velocity_array[i * 3 + axis] = velocities[i][axis]

    barrier = mp.Barrier(workers + 1)

    start_time = time.perf_counter()

    pool = mp.Pool(
        processes=workers,
        initializer=shared_worker_init,
        initargs=(
            position_shm.name,
            velocity_shm.name,
            barrier,
            n
        )
    )

    try:
        jobs = [
            pool.apply_async(
                shared_worker,
                ((worker_id, workers),)
            )
            for worker_id in range(workers)
        ]

        for _ in range(TIMESTEPS):
            barrier.wait()
            barrier.wait()
            barrier.wait()

        worker_pids = [
            job.get()
            for job in jobs
        ]

        pool.close()
        pool.join()

    except Exception:
        pool.terminate()
        pool.join()
        raise

    elapsed = time.perf_counter() - start_time

    final_positions = []
    final_velocities = []

    for i in range(n):
        final_positions.append([
            position_array[i * 3],
            position_array[i * 3 + 1],
            position_array[i * 3 + 2]
        ])

        final_velocities.append([
            velocity_array[i * 3],
            velocity_array[i * 3 + 1],
            velocity_array[i * 3 + 2]
        ])

    del position_array
    del velocity_array

    position_shm.close()
    velocity_shm.close()

    position_shm.unlink()
    velocity_shm.unlink()

    return (
        final_positions,
        final_velocities,
        elapsed,
        worker_pids
    )



def calculate_hash(positions, velocities):
    content = json.dumps(
        {
            "positions": positions,
            "velocities": velocities
        },
        sort_keys=True
    ).encode()

    return hashlib.sha256(content).hexdigest()



def calibrate():
    print("\n=== TASK 4 QUICK CALIBRATION ===")

    n1 = 10
    best_n1 = n1
    best_difference = float("inf")

    for attempt in range(MAX_CALIBRATION_ATTEMPTS):
        positions, velocities, elapsed = run_ipc(
            n1,
            workers=1
        )

        difference = abs(elapsed - TARGET_SECONDS)

        print(
            f"Attempt {attempt + 1}: "
            f"N1={n1} | Execution time={elapsed:.2f}s"
        )

        if difference < best_difference:
            best_difference = difference
            best_n1 = n1

        if 4.0 <= elapsed <= 6.0:
            best_n1 = n1
            break

        if elapsed > TARGET_SECONDS:
            next_n1 = max(
                MIN_N1,
                int(n1 * math.sqrt(TARGET_SECONDS / elapsed))
            )
        else:
            next_n1 = max(
                n1 + 1,
                int(n1 * math.sqrt(TARGET_SECONDS / elapsed))
            )

        if next_n1 == n1:
            break

        n1 = next_n1

        if n1 <= MIN_N1:
            break

    CONFIG_FILE.write_text(
        json.dumps({
            "N1": best_n1,
            "target_seconds": TARGET_SECONDS,
            "calibration_type": "quick_test"
        }, indent=4),
        encoding="utf-8"
    )

    print(f"\nCalibration finished. Selected N1={best_n1}")

    return best_n1



def run_trial(workers, n1, trial, baseline=None):
    n = max(
        1,
        round(math.sqrt(workers) * n1)
    )

    print(
        f"\nWorkers={workers} | "
        f"N={n} | Trial={trial}"
    )

    ipc_positions, ipc_velocities, ipc_time = run_ipc(
        n,
        workers
    )

    (
        shared_positions,
        shared_velocities,
        shared_time,
        worker_pids
    ) = run_shared(
        n,
        workers
    )

    ipc_hash = calculate_hash(
        ipc_positions,
        ipc_velocities
    )

    shared_hash = calculate_hash(
        shared_positions,
        shared_velocities
    )

    hash_match = ipc_hash == shared_hash

    if not hash_match:
        raise RuntimeError(
            "IPC and SharedMemory hashes do not match"
        )

    total_time = max(ipc_time, shared_time)

    alpha = 0.0
    if total_time > 0:
        alpha = 0.0

    weak_efficiency = (
        baseline / total_time
        if baseline is not None and total_time > 0
        else 1.0
    )

    scaled_speedup = (
        workers - alpha * (workers - 1)
    )

    record = {
        "task": 4,
        "workers": workers,
        "trial": trial,
        "N1": n1,
        "N": n,
        "timesteps": TIMESTEPS,
        "parent_pid": os.getpid(),
        "worker_pids": worker_pids,
        "ipc_seconds": ipc_time,
        "shared_memory_seconds": shared_time,
        "total_seconds": total_time,
        "alpha_p": alpha,
        "Eweak": weak_efficiency,
        "Sscaled": scaled_speedup,
        "ipc_hash": ipc_hash,
        "shared_memory_hash": shared_hash,
        "hash_match": hash_match
    }

    LOG_DIR.mkdir(exist_ok=True)

    with LOG_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")

    print(f"IPC time: {ipc_time:.3f}s")
    print(f"SharedMemory time: {shared_time:.3f}s")
    print(f"Hashes match: {hash_match}")
    print(f"SHA-256: {ipc_hash}")

    return total_time


def run_experiment(n1):
    print("\n=== TASK 4 N-BODY WEAK SCALING ===")

    baseline = None

    for workers in WORKERS:
        times = []

        for trial in range(1, TRIALS + 1):
            elapsed = run_trial(
                workers,
                n1,
                trial,
                baseline
            )

            times.append(elapsed)

            if workers == 1 and trial == 1:
                baseline = elapsed

        print(
            f"\nP={workers} | "
            f"Average={statistics.mean(times):.3f}s"
        )

    print("\n=== TASK 4 COMPLETED ===")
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
        if not CONFIG_FILE.exists():
            raise FileNotFoundError(
                "Run --calibrate before --run"
            )

        config = json.loads(
            CONFIG_FILE.read_text(encoding="utf-8")
        )

        run_experiment(config["N1"])


if __name__ == "__main__":
    mp.freeze_support()
    main()
