"""Exports the scored facts of a run's Harbor jobs to one JSON line per trial, without the task's
content or the agent's trajectory:

    python export_results.py --harness restate-harness --out ../results/restate-harness.jsonl ../jobs/restate-harness-full-* [...]

Per trial: the task, the verifier's reward, the exception type, the leaderboard's outcome, the
agent's execution time, the model calls and their tokens from the leaderboard's in-sandbox meter,
the cost at the leaderboard's price for the model (hlb.config.board_price), and the leaderboard's
answer-key verdict.

The outcome comes from the leaderboard's own code (hlb.scoring.trial_facts and hlb.scoring.outcome):
"pass", "fail", or "infra". A trial whose model received lines of the task's reference solution or
hidden tests is a fail, pass or not. An infrastructure failure is left out of the score and run
again: the agent never started, the run ended on a provider error or on a broken connection to the
sandbox, or grading could not run. answer_key is "received" in the first case, "requested" when the
model only asked for a copy of the benchmark (not scored), by the leaderboard's detector,
hlb.answer_keys.

One adjustment makes the same event grade the same way for both harnesses: when Hugging Face's
Sandbox API reports the sandbox's endpoint paused or in error, Pi's trial ends on that error
(RemoteProtocolError or SandboxError, which the leaderboard counts as infrastructure failures),
because Harbor streams Pi's command from the sandbox. Restate Harness's runner waits on Restate
Cloud instead, so Harbor records only the agent timeout that follows. Such a trial is graded as the
SandboxError it was.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
from datetime import datetime

from hlb import answer_keys, config, scoring

BENCH = "terminal-bench-2.1"
MODEL = "deepseek-ai/DeepSeek-V4.1-Flash"
# The leaderboard's price for the model, in USD per million input, cached input and output tokens.
PRICE = config.board_price(MODEL)
SANDBOX_DIED = ("The endpoint is paused", "Your endpoint is in error")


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


def trial(folder: str, harness: str) -> dict | None:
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
    fact = scoring.trial_facts(result, meter, harness=harness, run_id=os.path.basename(os.path.dirname(folder)),
                               benchmark=BENCH, answer_key=evidence)
    log = read(os.path.join(folder, "trial.log")) or ""
    if fact["exception"] == "AgentTimeoutError" and any(s in log for s in SANDBOX_DIED):
        fact = {**fact, "exception": "SandboxError"}
    return {
        "trial": os.path.basename(folder),
        "task": task,
        "reward": ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward") or 0.0,
        "exception": fact["exception"],
        "outcome": scoring.outcome(fact),
        "agent_seconds": seconds(result.get("agent_execution")),
        "model_calls": len(calls),
        "input_tokens": i,
        "cached_tokens": c,
        "output_tokens": o,
        "cost_usd": round(((i - c) * PRICE["input"] + c * PRICE["cached_input"] + o * PRICE["output"]) / 1e6, 6),
        "answer_key": "received" if evidence.get("received") else "requested" if evidence.get("requested") else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--harness", required=True, help="the harness's name, such as restate-harness or pi")
    parser.add_argument("--out", required=True)
    parser.add_argument("jobs", nargs="+")
    args = parser.parse_args()
    rows = []
    for job in args.jobs:
        for folder in sorted(glob.glob(os.path.join(job, "*__*"))):
            row = trial(folder, args.harness)
            if row:
                rows.append(row)
    rows.sort(key=lambda r: (r["task"], r["trial"]))
    with open(args.out, "w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    print(f"{len(rows)} trials -> {args.out}")


if __name__ == "__main__":
    main()
