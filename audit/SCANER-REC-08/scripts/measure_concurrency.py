"""REC-08: what happens to a running SCANER under concurrent requests.

F-PERF-001 was registered during Phase O: six concurrent reads from the
Dashboard lost three, and a probe outside the browser reproduced it -- clean
at two, three and four; one failure in thirty-six at six; thirty-one in
forty-eight at eight. The failures were client-side connection resets while
the server logged HTTP 200 for every request, so the cause was left open and
the Dashboard was given a batching bound rather than a cure.

This script is that probe, kept, so the measurement can be repeated against
any build instead of quoted from a report.

It runs against a disposable **encrypted** workspace, because that is the
configuration an operator has and it is not the one the test suite runs in.

    python measure_concurrency.py [--levels 2 4 6 8] [--rounds 6]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (str(ROOT / "audit" / "SCANER-REC-05" / "scripts"),
             str(ROOT / "audit" / "SCANER-REC-04")):
    if path not in sys.path:
        sys.path.insert(0, path)

from _harness import make_scratch                              # noqa: E402
from verify_browser_journey import Scaner, free_port           # noqa: E402

EVIDENCE = ROOT / "audit" / "SCANER-REC-08" / "evidence"
#: What the Cases workspace asks for in one Promise.all, plus the reads the
#: Dashboard makes. Real endpoints, not a synthetic echo.
PATHS = ["/api/v1/cases", "/api/v1/profiles", "/api/v1/documents",
         "/api/v1/cases/templates", "/api/v1/system/jobs",
         "/api/v1/system/audit", "/api/v1/templates", "/api/v1/health"]


def burst(app, width):
    """`width` requests at once. Returns (failures, statuses)."""
    results: list = []
    lock = threading.Lock()
    start = threading.Barrier(width, timeout=60)

    def call(path):
        try:
            start.wait()
            status, _ = app.get(path)
            with lock:
                results.append({"path": path, "status": status})
        except Exception as exc:                               # noqa: BLE001
            with lock:
                results.append({"path": path,
                                "error": f"{type(exc).__name__}: {exc}"})

    threads = [threading.Thread(target=call, args=(PATHS[i % len(PATHS)],))
               for i in range(width)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=90)
    failures = [r for r in results
                if "error" in r or r.get("status", 500) >= 400]
    return failures, results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--levels", nargs="*", type=int,
                        default=[2, 3, 4, 6, 8, 12])
    parser.add_argument("--rounds", type=int, default=6)
    args = parser.parse_args()
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    scratch = make_scratch("rec08-concurrency")
    app = Scaner(pathlib.Path(scratch) / "workspace", free_port())
    report = {"levels": {}, "rounds": args.rounds, "encrypted": True}
    try:
        app.start()
        app.sign_in()
        report["server"] = app.base.split("//")[-1].split(":")[0]
        for width in args.levels:
            failed = attempted = 0
            samples = []
            for _ in range(args.rounds):
                failures, results = burst(app, width)
                failed += len(failures)
                attempted += len(results)
                samples.extend(failures[:2])
                time.sleep(0.3)
            report["levels"][str(width)] = {
                "attempted": attempted, "failed": failed,
                "examples": samples[:4]}
            print(f"  concurrency {width:>2}: {failed}/{attempted} failed"
                  + (f"  e.g. {samples[0]}" if samples else ""))
    finally:
        app.stop()
        log = pathlib.Path(scratch) / "scaner-server.log"
        if log.exists():
            text = log.read_text(errors="replace")
            report["server_log_errors"] = [
                line for line in text.splitlines()
                if '"status": 5' in line or "Traceback" in line][:10]
        (EVIDENCE / "concurrency.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8")
        shutil.rmtree(scratch, ignore_errors=True)
    total = sum(v["failed"] for v in report["levels"].values())
    print(f"\ntotal failures: {total}")
    print(f"evidence {EVIDENCE / 'concurrency.json'}")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
