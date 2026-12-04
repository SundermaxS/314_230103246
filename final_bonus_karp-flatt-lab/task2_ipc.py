"""Task 2: iterative 1-D stencil with repeated chunk serialization."""
import os, time
from multiprocessing import Pool
from common import telemetry_start, telemetry_finish, append_log, digest, report

STEPS = int(os.environ.get("STENCIL_STEPS", "30"))
SIZE = int(os.environ.get("STENCIL_SIZE", "2400"))

def update_chunk(args):
    data, lo, hi = args
    out = []
    n = len(data)
    for i in range(lo, hi):
        left = data[i-1] if i > 0 else data[i]
        right = data[i+1] if i + 1 < n else data[i]
        out.append((left + 2 * data[i] + right) // 4)
    return lo, out, os.getpid()

def run_sim(p):
    data = bytearray((i * 17 + 31) % 256 for i in range(SIZE))
    pids = []
    if p == 1:
        for _ in range(STEPS):
            _, out, pid = update_chunk((data, 0, SIZE))
            data = bytearray(out)
            pids.append(pid)
    else:
        bounds = [(SIZE*i//p, SIZE*(i+1)//p) for i in range(p)]
        with Pool(p) as pool:
            for _ in range(STEPS):
                args = [(bytes(data), lo, hi) for lo, hi in bounds]
                parts = pool.map(update_chunk, args)
                nxt = bytearray(SIZE)
                for lo, values, pid in parts:
                    nxt[lo:lo+len(values)] = bytes(values)
                    pids.append(pid)
                data = nxt
    return data, pids

def main():
    baseline = None
    for p in (1, 2, 4, 8):
        start = telemetry_start()
        t0 = time.perf_counter()
        output, pids = run_sim(p)
        elapsed = time.perf_counter() - t0
        h = digest(output)
        if p == 1: baseline = elapsed
        row = telemetry_finish(start, "task2", "pool_map_pickle", p, elapsed, h, pids,
                               {"steps": STEPS, "size": SIZE})
        append_log("task2.jsonl", row)
        report("task2", "pool_map", p, elapsed, baseline, h)
    print("All worker counts should produce the same SHA-256 hash.")

if __name__ == "__main__":
    main()
