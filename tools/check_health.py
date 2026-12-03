"""Run the shared offline engineering checks (not deployment acceptance)."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys


CHECKS = (
    ("POR-1 archive", ("tools/verify_por1_archive.py",)),
    ("Unit tests", ("-m", "unittest", "discover", "-s", "tests", "-v")),
)


def check(repo: Path) -> int:
    first = repo / CHECKS[0][1][0]
    if not first.is_file() or not (repo / "tests").is_dir():
        print(f"ERROR: incomplete quant-lab checkout: {repo}", file=sys.stderr)
        return 1
    failed = []
    for label, args in CHECKS:
        print(f"== {label} ==", flush=True)
        try:
            result = subprocess.run([sys.executable, "-B", *args], cwd=repo, check=False)
        except OSError as exc:
            print(f"ERROR: could not run {label}: {exc}", file=sys.stderr)
            failed.append(label)
            continue
        if result.returncode:
            print(f"FAIL: {label} (exit {result.returncode})", file=sys.stderr)
            failed.append(label)
    if failed:
        print("Offline health check failed: " + ", ".join(failed), file=sys.stderr)
        return 1
    print("Offline health check passed: POR-1 archive and unit tests")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    return check(Path(__file__).resolve().parents[1])


if __name__ == "__main__":
    sys.exit(main())
