"""Replay the published regression set on the current interpreter, without requests."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(command, path, expected, *extra):
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "paper_preflight",
            command,
            path,
            "--strict",
            "--format",
            "json",
            *extra,
        ],
        cwd=ROOT,
        capture_output=True,
        encoding="utf8",
    )
    if proc.returncode != expected:
        raise RuntimeError((command, path, proc.returncode, proc.stderr))
    return json.loads(proc.stdout)


def expect(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def main():
    records = run(
        "cite",
        "examples/benchmark_30.bib",
        1,
        "--offline-fixture",
        "examples/benchmark_30.json",
        "--enable-title-lookup",
    )
    expect(
        records["counts"],
        dict(review=37, invalid=1, mismatch=3, ambiguous=1, unverified=0),
    )
    expect(records["lookups"], 39)
    expect(
        {r["input"]["label"]: r["status"] for r in records["results"]},
        json.loads((ROOT / "examples/expected.json").read_text()),
    )
    print("cite", records["counts"])
    expect(
        run(
            "cite", "benchmark/dora.bib", 0, "--offline-fixture", "benchmark/dora.json"
        )["counts"]["review"],
        1,
    )
    expect(run("tables", "benchmark/dora-raw.tex", 0)["rules"], {"TABLE.MACRO": 1})
    flat = run("tables", "benchmark/dora-flat.tex", 1)
    expect(flat["rules"]["TABLE.AVG"], 19)
    expect(
        [(r["rule"], r["line"]) for r in flat["findings"] if r["status"] == "FAIL"],
        [("TABLE.AVG", 13)],
    )
    print("tables", flat["counts"])
    leaks = run("blind", "benchmark/leaks.tex", 1)
    expect(leaks["counts"], dict(PASS=0, FAIL=6, WARN=1, SKIP=0))
    print("blind", leaks["counts"])
    figures = run("figs", "benchmark", 1)
    expect(figures["counts"], dict(PASS=1, FAIL=1, WARN=2, SKIP=1))
    print("figs", figures["counts"])
    suite = run(
        "check",
        "benchmark",
        1,
        "--offline-fixture",
        "benchmark/dora.json",
        "--summary-only",
    )
    expect(set(suite), {"counts", "rules"})
    expect(suite["counts"], dict(PASS=27, FAIL=8, WARN=4, SKIP=12))
    print("check", suite["counts"])


if __name__ == "__main__":
    main()
