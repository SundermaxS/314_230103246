
import json
import math
import os
import sys
from collections import defaultdict

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")

FILES = {
    1: "task1_n1.json",
    2: "task2_m1.json",
    3: "task3_k1.json",
    4: "task4_n1.json",
}

MIN_RUNTIME = 5700

ALIASES = {
    "p": ("p", "workers", "processes", "num_workers"),
    "time": ("Tp", "wall_time_s", "elapsed_s", "total_time",
             "duration_s", "runtime_s", "execution_time"),
    "alpha": ("alpha_p", "alpha"),
    "efficiency": ("Eweak", "Eweak_p", "weak_efficiency"),
    "speedup": ("Sscaled", "Sscaled_p", "scaled_speedup"),
    "setup": ("Tsetup", "setup_time"),
    "parallel": ("Tparallel", "parallel_time"),
    "reduce": ("Treduce", "reduce_time", "reduction_time"),
    "hash": ("sha256", "output_hash", "result_hash", "digest"),
    "trial": ("trial", "trial_id", "repeat"),
    "mode": ("mode", "method", "implementation", "variant"),
}


def get_value(record, field, default=None):
    for key in ALIASES[field]:
        if key in record:
            return record[key]
    return default


def read_logs():
    logs = {}
    errors = []

    for task, filename in FILES.items():
        path = os.path.join(LOG_DIR, filename)

        if not os.path.isfile(path):
            errors.append(f"Missing file: logs/{filename}")
            continue

        records = []

        try:
            with open(path, "r", encoding="utf-8") as file:
                for line_number, line in enumerate(file, 1):
                    if not line.strip():
                        continue

                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError as error:
                        errors.append(
                            f"{filename}:{line_number}: Invalid JSON ({error})"
                        )
                        continue

                    if not isinstance(record, dict):
                        errors.append(
                            f"{filename}:{line_number}: Expected JSON object"
                        )
                        continue

                    p = get_value(record, "p")
                    duration = get_value(record, "time")

                    if p is None or duration is None:
                        errors.append(
                            f"{filename}:{line_number}: Missing worker count or runtime"
                        )
                        continue

                    try:
                        p = int(p)
                        duration = float(duration)

                        if p < 1 or not math.isfinite(duration) or duration < 0:
                            raise ValueError("Invalid p or runtime")

                    except (ValueError, TypeError):
                        errors.append(
                            f"{filename}:{line_number}: Invalid p or runtime value"
                        )
                        continue

                    records.append(record)

        except OSError as error:
            errors.append(f"Cannot read {filename}: {error}")
            continue

        if not records:
            errors.append(f"No valid records in {filename}")
            continue

        logs[task] = records

    return logs, errors


def check_task4_hashes(records):
    pairs = defaultdict(dict)
    errors = []

    for index, record in enumerate(records):
        mode = str(get_value(record, "mode", "")).lower()
        p = get_value(record, "p")
        trial = get_value(record, "trial", index)

        # Support records containing both hashes.
        ipc_hash = record.get("ipc_hash")
        shm_hash = record.get("shared_memory_hash",
                              record.get("shm_hash"))

        if ipc_hash is not None and shm_hash is not None:
            if ipc_hash != shm_hash:
                errors.append(
                    f"Task 4: Hash mismatch for p={p}, trial={trial}"
                )
            continue

        digest = get_value(record, "hash")

        if digest is None:
            errors.append(
                f"Task 4: Missing output hash in record {index + 1}"
            )
            continue

        if "ipc" in mode or "queue" in mode:
            pairs[(p, trial)]["ipc"] = digest
        elif "shared" in mode or "shm" in mode:
            pairs[(p, trial)]["shm"] = digest
        else:
            errors.append(
                f"Task 4: Unknown exchange mode in record {index + 1}"
            )

    for key, values in pairs.items():
        if "ipc" not in values or "shm" not in values:
            errors.append(
                f"Task 4: Incomplete hash pair for p={key[0]}, trial={key[1]}"
            )
        elif values["ipc"] != values["shm"]:
            errors.append(
                f"Task 4: IPC/SharedMemory hash mismatch for p={key[0]}, "
                f"trial={key[1]}"
            )

    return errors


def calculate_metrics(task, records):
    grouped = defaultdict(list)

    for record in records:
        p = int(get_value(record, "p"))
        grouped[p].append(record)

    rows = []

    for p in sorted(grouped):
        for record in grouped[p]:
            tp = float(get_value(record, "time"))

            alpha = get_value(record, "alpha")

            if alpha is None:
                setup = float(get_value(record, "setup", 0))
                reduce = float(get_value(record, "reduce", 0))
                alpha = (setup + reduce) / tp if tp > 0 else 0

            alpha = float(alpha)

            efficiency = get_value(record, "efficiency")
            if efficiency is None:
                efficiency = None

            speedup = get_value(record, "speedup")
            if speedup is None:
                speedup = p - alpha * (p - 1)

            work_ratio = math.sqrt(p) if task == 4 else p

            rows.append({
                "task": task,
                "p": p,
                "work": work_ratio,
                "time": tp,
                "alpha": alpha,
                "efficiency": efficiency,
                "speedup": float(speedup),
            })

    baseline = next(
        (row["time"] for row in rows if row["p"] == 1),
        None
    )

    for row in rows:
        if row["efficiency"] is None:
            row["efficiency"] = (
                baseline / row["time"]
                if baseline is not None and row["time"] > 0
                else 0
            )

    return rows


def print_summary(all_rows):
    print("\n" + "=" * 100)
    print("             GUSTAFSON'S LAW - WEAK SCALING VERIFICATION")
    print("=" * 100)

    header = (
        f"{'Task':<7} {'p':>4} {'W(p)/W1':>12} "
        f"{'Tp (s)':>12} {'alpha_p':>12} "
        f"{'Eweak':>12} {'Sscaled':>12}"
    )

    print(header)
    print("-" * 100)

    for row in all_rows:
        print(
            f"{row['task']:<7} "
            f"{row['p']:>4} "
            f"{row['work']:>12.2f} "
            f"{row['time']:>12.3f} "
            f"{row['alpha']:>12.4f} "
            f"{row['efficiency']:>12.4f} "
            f"{row['speedup']:>12.4f}"
        )

    print("=" * 100)


def main():
    print("=" * 65)
    print("GUSTAFSON SCALING LAB - FINAL VERIFICATION")
    print("=" * 65)

    logs, errors = read_logs()

    if errors:
        print("\n[ERRORS]")
        for error in errors:
            print("[FAIL]", error)

    total_runtime = 0
    all_rows = []

    for task in sorted(logs):
        records = logs[task]

        runtime = sum(
            float(get_value(record, "time"))
            for record in records
        )

        total_runtime += runtime

        rows = calculate_metrics(task, records)
        all_rows.extend(rows)

        print(
            f"[OK] Task {task}: {len(records)} records | "
            f"{runtime:.2f} seconds"
        )

    if 4 in logs:
        hash_errors = check_task4_hashes(logs[4])

        if hash_errors:
            errors.extend(hash_errors)
            for error in hash_errors:
                print("[FAIL]", error)
        else:
            print("[OK] Task 4: IPC and SharedMemory hashes match")

    print_summary(all_rows)

    print("\nRUNTIME VERIFICATION")
    print("-" * 65)
    print(f"Total recorded runtime: {total_runtime:.2f} seconds")
    print(f"Required runtime:       {MIN_RUNTIME} seconds")
    print(f"Recorded minutes:       {total_runtime / 60:.2f}")

    if total_runtime >= MIN_RUNTIME:
        print("[OK] Minimum 95-minute runtime requirement satisfied")
    else:
        errors.append("Total runtime is below 5700 seconds")
        print("[FAIL] Minimum runtime requirement NOT satisfied")

    print("\nFINAL RESULT")
    print("-" * 65)

    if len(logs) != 4:
        errors.append("One or more task log files are missing or invalid")

    if errors:
        print(f"VERIFICATION FAILED: {len(errors)} error(s)")
        sys.exit(1)

    print("ALL VERIFICATION CHECKS PASSED")
    print("All four task logs are readable.")
    print("Runtime requirement satisfied.")
    print("Task 4 output hashes are consistent.")
    print("=" * 65)


if __name__ == "__main__":
    main()
