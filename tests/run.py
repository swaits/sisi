"""The whole suite, in parallel: what `sisi release` and CI run. Stdlib only.

Each process runs part of one test module: a big module is cut into shards that take every n-th test, so one long
module does not set the wall time. A shard that fails, dies or never reports its counts fails the run.

    python3 tests/run.py            the whole suite, one process per idle CPU (at least four)
    python3 tests/run.py -j 4       at most four at once
"""
import glob, os, re, subprocess, sys, time, unittest
from concurrent.futures import ThreadPoolExecutor, as_completed

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
PER_SHARD = 12  # tests per process, about: fewer means more interpreter starts, more means a longer last shard
DONE = "run.py ran"


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def shard(module, i, n):
    """Every n-th test of one module, from the i-th. A module that does not import is a failing test here."""
    found = list(cases(unittest.defaultTestLoader.discover(TESTS, pattern=module)))
    result = unittest.TextTestRunner(warnings="default").run(unittest.TestSuite(found[i::n]))
    print("\n%s %d skipped %d" % (DONE, result.testsRun, len(result.skipped)), flush=True)
    return 0 if result.wasSuccessful() else 1


def shards():
    """(module, i, n) for every test*.py, the biggest modules first. The count only sizes the shards."""
    out = []
    for path in sorted(glob.glob(os.path.join(TESTS, "test*.py")), key=os.path.getsize, reverse=True):
        with open(path, encoding="utf-8") as f:
            count = len(re.findall(r"^\s*def test", f.read(), re.M))
        n = max(1, -(-count // PER_SHARD))
        out += [(os.path.basename(path), i, n) for i in range(n)]
    return out


def start(job):
    module, i, n = job
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--shard", module, str(i), str(n)], cwd=REPO,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    counts = re.findall(r"^%s (\d+) skipped (\d+)$" % DONE, r.stdout, re.M)
    return job, r, tuple(map(int, counts[-1])) if counts else None


def report(job, r):
    """The FAIL and ERROR blocks; for a process that died without them, the start and end of what it said."""
    lines = r.stderr.splitlines()
    first = next((k for k, line in enumerate(lines) if line.startswith("=" * 70)), None)
    if first is not None:
        lines = lines[first:]
    elif len(lines) > 80:
        lines = lines[:40] + ["..."] + lines[-40:]
    print("\n#### %s (shard %d of %d), exit %d. Its FAIL and ERROR blocks, else what it said:" % (job[0], job[1] + 1, job[2], r.returncode))
    print("\n".join(lines), flush=True)


def idle_cpus():
    """One process per CPU not already busy, at least four: more only add to an overloaded machine's load, and four
    already took 39 minutes at load 90 to 130, so fewer would likely pass a release's hour."""
    cpus = os.cpu_count() or 4
    return min(cpus, max(4, cpus - round(os.getloadavg()[0])))


def main(jobs):
    began, ran, skipped, bad = time.time(), 0, 0, []
    todo = shards()
    pool = ThreadPoolExecutor(jobs)
    try:
        for future in as_completed([pool.submit(start, job) for job in todo]):
            job, r, counts = future.result()
            if counts:
                ran, skipped = ran + counts[0], skipped + counts[1]
            if r.returncode or not counts:
                bad.append(job[0])
                report(job, r)  # as soon as it is known, so a failure is read before the run ends
    finally:
        pool.shutdown(cancel_futures=True)  # after Ctrl-C no further process starts
    print("\nRan %d tests (%d skipped) in %.1fs: %d processes, %d at once" % (ran, skipped, time.time() - began, len(todo), jobs))
    if bad or not ran:
        print("FAILED: %s" % (", ".join(sorted(set(bad))) or "no tests ran"))
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.path[0] = REPO  # as `python3 -m unittest` has it: `sisi` and `tests` import from the checkout
    if sys.argv[1:2] == ["--shard"]:
        sys.exit(shard(sys.argv[2], int(sys.argv[3]), int(sys.argv[4])))
    sys.exit(main(int(sys.argv[2]) if sys.argv[1:2] == ["-j"] else idle_cpus()))
