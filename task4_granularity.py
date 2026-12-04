"""Task 4: irregular Mandelbrot escape-time work; static vs dynamic chunks."""
import os, time
from multiprocessing import Pool
from common import telemetry_start, telemetry_finish, append_log, digest, report

M = int(os.environ.get("MANDELBROT_ITEMS", "1200"))
MAX_ITER = int(os.environ.get("MANDELBROT_MAX_ITER", "350"))

def mandel(item):
    idx, max_iter = item
    # Asymmetric region gives a skewed distribution of escape-time costs.
    x = -0.82 + (idx % 1000) / 1000.0 * 0.18
    y = -0.12 + ((idx * 37) % 1000) / 1000.0 * 0.24
    zx = zy = 0.0
    count = 0
    while zx*zx + zy*zy <= 4.0 and count < max_iter:
        zx, zy = zx*zx - zy*zy + x, 2*zx*zy + y
        count += 1
    return idx, count

def run(p, chunksize):
    items = [(i, MAX_ITER) for i in range(M)]
    output = [0] * M
    with Pool(p) as pool:
        for idx, value in pool.imap_unordered(mandel, items, chunksize=chunksize):
            output[idx] = value
    return output

def main():
    baseline = None
    expected = None
    for p in (1, 4, 8):
        regimes = [("static", max(1, M//p))] if p == 1 else [
            ("static", max(1, M//p)),
            ("medium", max(1, M//(8*p))),
            ("dynamic", 1)]
        for mode, chunk in regimes:
            start = telemetry_start()
            t0 = time.perf_counter()
            output = run(p, chunk)
            elapsed = time.perf_counter() - t0
            h = digest(output)
            if p == 1:
                baseline, expected = elapsed, h
            elif h != expected:
                raise RuntimeError("Mandelbrot output hash changed across schedules")
            row = telemetry_finish(start, "task4", mode, p, elapsed, h, [],
                                   {"items": M, "max_iterations": MAX_ITER, "chunksize": chunk,
                                    "matches_baseline": h == expected})
            append_log("task4.jsonl", row)
            report("task4", mode, p, elapsed, baseline, h)
    print("All scheduling regimes produced identical ordered output.")

if __name__ == "__main__":
    main()
