"""Exports the scored facts of a run's Harbor jobs to one JSON line per trial, without the task's
content or the agent's trajectory:

    python export_results.py --out ../results/restate-harness.jsonl ../jobs/restate-harness-full-* [...]

Per trial: the task, the reward, the exception type, whether it was an infrastructure failure (the
agent never started), the agent's execution time, the model calls and their tokens from the
leaderboard's in-sandbox meter, the cost at DeepInfra's list price (the leaderboard's pricing
basis), and the leaderboard's answer-key verdict: "received" when the model received lines of the
task's reference solution or hidden tests (the leaderboard counts the trial as a fail, pass or
not), "requested" when it only asked for a copy of the benchmark (not scored), by the
leaderboard's own detector, hlb.answer_keys.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
from datetime import datetime

from hlb import answer_keys

BENCH = "terminal-bench-2.1"
LIST_PRICE = (0.20, 0.006, 0.60)  # per million input, cached input and output tokens


def seconds(span: dict | None) -> float | None:
    if not span or not span.get("started_at") or not span.get("finished_at"):
        return None
    parse = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))  # noqa: E731
    return (parse(span["finished_at"]) - parse(span["started_at"])).total_seconds()


def read(path: str) -> str | None:
    return open(path, errors="ignore").read() if os.path.exists(path) else None


def meter_calls(meter_text: str | None) -> list[dict]:
    """The meter's record of each finished model call; it also logs each call's opening, without counts."""
    if not meter_text:
        return []
    records = (json.loads(line) for line in meter_text.splitlines() if line.strip())
    return [r for r in records if r.get("path") and "output" in r]


def trial(folder: str) -> dict | None:
    try:
        result = json.load(open(os.path.join(folder, "result.json")))
    except (OSError, ValueError):
        return None
    if not result.get("finished_at"):
        return None
    task = os.path.basename(folder).split("__")[0]
    exception = (result.get("exception_info") or {}).get("exception_type")
    meter = read(os.path.join(folder, "agent", "hlb-meter.jsonl"))
    calls = meter_calls(meter)
    i = sum(r.get("input") or 0 for r in calls)  # including cached input
    c = sum(r.get("cached") or 0 for r in calls)
    o = sum(r.get("output") or 0 for r in calls)
    evidence = answer_keys.trial_evidence(BENCH, task, read(os.path.join(folder, "hlb-record.jsonl")), meter, None)
    return {
        "trial": os.path.basename(folder),
        "task": task,
        "reward": ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward") or 0.0,
        "exception": exception,
        "infra": bool(exception and not result.get("agent_execution")),
        "agent_seconds": seconds(result.get("agent_execution")),
        "model_calls": len(calls),
        "input_tokens": i,
        "cached_tokens": c,
        "output_tokens": o,
        "cost_usd": round(((i - c) * LIST_PRICE[0] + c * LIST_PRICE[1] + o * LIST_PRICE[2]) / 1e6, 6),
        "answer_key": "received" if evidence.get("received") else "requested" if evidence.get("requested") else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("jobs", nargs="+")
    args = parser.parse_args()
    rows = []
    for job in args.jobs:
        for folder in sorted(glob.glob(os.path.join(job, "*__*"))):
            row = trial(folder)
            if row:
                rows.append(row)
    rows.sort(key=lambda r: (r["task"], r["trial"]))
    with open(args.out, "w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    print(f"{len(rows)} trials -> {args.out}")


if __name__ == "__main__":
    main()
