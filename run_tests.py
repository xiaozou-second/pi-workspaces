"""Run every headless test script with localhost proxy bypassed."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TESTS = ("test_app.py", "test_remote.py", "test_rank.py")


def main() -> int:
    env = dict(os.environ)
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"
    failed: list[str] = []
    for name in TESTS:
        started = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, str(HERE / name)],
            env=env, capture_output=True, text=True, timeout=300,
        )
        took = time.perf_counter() - started
        if proc.returncode == 0:
            print(f"[ok]   {name} ({took:.1f}s)")
        else:
            print(f"[FAIL] {name} ({took:.1f}s)")
            tail = (proc.stdout or "")[-3000:] + (proc.stderr or "")[-2000:]
            print(tail)
            failed.append(name)
    if failed:
        print("failed:", ", ".join(failed))
        return 1
    print("all tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
