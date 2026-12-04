"""Validate available JSONL measurements and print a compact summary."""
import json
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "logs"

def read_rows():
    rows = []
    for name in ("task1.jsonl", "task2.jsonl", "task3.jsonl", "task4.jsonl"):
        path = LOGS / name
        if not path.exists():
            print(f"WARNING: missing {path}")
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows

def main():
    rows = read_rows()
    groups = defaultdict(list)
    for row in rows:
        groups[row["task"]].append(row)

    print(f"{'TASK':8} {'MODE':20} {'P':>2} {'T(s)':>10} {'S(p)':>9} {'E(p)':>9} {'e(p)':>10} {'HASH'}")
    print("-" * 105)
    for task, items in sorted(groups.items()):
        # Use the first p=1 measurement for the task as the reference.
        base_row = next((r for r in items if r["workers"] == 1), None)
        if not base_row:
            print(f"{task}: no p=1 baseline; cannot calculate speedup")
            continue
        t1 = base_row["elapsed_seconds"]
        baseline_hash = base_row["sha256"]
        for r in items:
            p, tp = r["workers"], r["elapsed_seconds"]
            speedup = t1/tp if tp else 0
            efficiency = speedup/p
            e = "N/A" if p == 1 else f"{(p*tp-t1)/(t1*(p-1)):.5f}"
            hash_ok = r["sha256"] == baseline_hash
            print(f"{task:8} {r['mode']:20} {p:2d} {tp:10.4f} {speedup:9.3f} "
                  f"{efficiency:9.3f} {e:>10} {'OK' if hash_ok else 'MISMATCH'}")
    total = sum(r.get("elapsed_seconds", 0) for r in rows)
    print("-" * 105)
    print(f"Trials: {len(rows)} | recorded benchmark time: {total:.2f}s ({total/60:.2f} min)")
    if total < 7000:
        print("RUNTIME CHECK: NOT MET (the PDF requires at least 7,000 seconds).")
    else:
        print("RUNTIME CHECK: met.")
    print("Note: this verifier reports recorded measurements; it does not authenticate Git history.")

if __name__ == "__main__":
    main()
