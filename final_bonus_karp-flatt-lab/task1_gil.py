"""Task 1: pure-Python modular work; compare threads and processes."""
import hashlib, os, time
import platform
import getpass
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
from common import telemetry_start, telemetry_finish, append_log, digest, report

def seed_value():
    identity = f"{platform.node()}:{getpass.getuser()}"
    return int(hashlib.sha256(identity.encode()).hexdigest()[:12], 16)

def work(job):
    seed, count = job
    x = seed | 1
    checksum = 0
    for i in range(count):
        x = (pow((x + i + 17) % 1000003, 65537, 1000000007) + 1) % 1000000007
        # A small deterministic primality-style trial workload
        n = (x % 997) + 2
        prime = 1
        for d in range(2, int(n ** 0.5) + 1):
            if n % d == 0:
                prime = 0
                break
        checksum = (checksum + x + prime) & 0xFFFFFFFF
    return os.getpid(), checksum

def main():
    fast = os.environ.get("FAST_MODE", "1") == "1"
    count = int(os.environ.get("TASK1_ITERATIONS", "1500" if fast else "30000"))
    jobs_n = 8
    seed = seed_value()
    baseline = None
    configs = [("serial", 1)]
    configs += [(mode, p) for mode in ("threads", "processes") for p in (2, 4, 8)]
    for mode, p in configs:
        start = telemetry_start()
        t0 = time.perf_counter()
        jobs = [(seed + j * 7919, count) for j in range(jobs_n)]
        if mode == "serial":
            results = [work(j) for j in jobs]
        else:
            Executor = ThreadPoolExecutor if mode == "threads" else ProcessPoolExecutor
            with Executor(max_workers=p) as ex:
                results = list(ex.map(work, jobs))
        elapsed = time.perf_counter() - t0
        value_hash = digest([r[1] for r in results])
        pids = [r[0] for r in results]
        if mode == "serial":
            baseline = elapsed
        row = telemetry_finish(start, "task1", mode, p, elapsed, value_hash, pids,
                               {"iterations_per_job": count, "jobs": jobs_n})
        append_log("task1.jsonl", row)
        report("task1", mode, p, elapsed, baseline, value_hash)
    print("FAST_MODE =", fast, "| increase TASK1_ITERATIONS for a longer benchmark")

if __name__ == "__main__":
    main()
