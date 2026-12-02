"""Save the Harness Leaderboard's current Terminal-Bench 2.1 results for one model and effort.

    python fetch_leaderboard.py [--out ../results/leaderboard-snapshot.json]
    python fetch_leaderboard.py --trials-from DIR   # add the trial facts to the saved snapshot

The board's page (harness-hub/harness-leaderboard on Hugging Face) embeds its data as JSON in a
<script id="hlb-data"> tag. This keeps, per harness, the Terminal-Bench 2.1 cell the board
computes (hlb.scoring.cell: rate = mean over tasks of each task's pass rate, ci = Wilson interval
over the tasks) and the harness's display name and version.

The board also publishes one row per trial in its public results bucket (results/trials.csv.gz,
release in results/index.json). From these rows, this adds per harness the facts the cell doesn't
carry: the trials that count as fails because the model received the task's answer (verdict_reason
answer_key) or because a rule in the run's invalid.json says so after a reading of the trial
(invalid_rule), how many of those the verifier passed (in all, and of the rule fails alone), the pass rate with the verifier's grade for
them, the median agent time, and the tokens per trial split into input, cached input, and output.
The bucket must be at the page's release, and the rows must recount to the page's pass rate.

The board's page and bucket move to a new release when the board changes. --trials-from keeps the
saved snapshot's cells and adds the facts from an index.json and trials.csv.gz downloaded from the
bucket at the snapshot's release.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import re
import statistics
import urllib.request
from collections import defaultdict
from pathlib import Path

URL = "https://harness-hub-harness-leaderboard.hf.space/"
BUCKET = "https://huggingface.co/buckets/joelniklaus/harness-leaderboard/resolve/results/"
MODEL = "deepseek-ai/DeepSeek-V4.1-Flash"
EFFORT = "high"
BENCH = "terminal-bench-2.1"
KEEP = ("n_trials", "n_scored", "n_pass", "n_infra", "n_tasks", "rate", "ci", "pass_any3", "cost_per_trial",
        "cost_per_pass", "tokens_per_trial", "calls_per_trial", "model_s_per_trial", "agent_s_per_trial")
SET_ASIDE = ("answer_key", "invalid_rule")  # verdict reasons that make a trial a fail whatever its reward


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "harness-bench"})
    return urllib.request.urlopen(req, timeout=120).read()


def page() -> dict:
    html = get(URL).decode()
    m = re.search(r'<script[^>]*id="hlb-data"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise SystemExit("no hlb-data script on the page")
    data = json.loads(m.group(1))
    cells = data["leaderboard"][MODEL]["stages"]["full"]["efforts"][EFFORT]["harnesses"]
    names = data["config"]["harnesses"]
    return {
        "source": URL, "generated_at": data["generated_at"], "version": data["version"],
        "model": MODEL, "effort": EFFORT, "benchmark": BENCH,
        "served": data["leaderboard"][MODEL]["stages"]["full"]["efforts"][EFFORT].get("served"),
        "harnesses": {
            h: {"display": names.get(h, {}).get("display", h), "version": "/".join(v.get("versions") or []),
                **{k: v["benchmarks"][BENCH].get(k) for k in KEEP}}
            for h, v in cells.items() if BENCH in v.get("benchmarks", {})
        },
    }


def by_tasks(rows: list[dict], passed) -> float:
    tasks: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        tasks[r["task"]].append(passed(r))
    return sum(sum(v) / len(v) for v in tasks.values()) / len(tasks)


def add_trial_facts(snapshot: dict, index: dict, trials_csv: str) -> None:
    if index.get("release") != snapshot["version"]:
        raise SystemExit(f"the bucket is at release {index.get('release')}, the snapshot at {snapshot['version']}")
    rows = [r for r in csv.DictReader(io.StringIO(trials_csv))
            if r["model"] == MODEL and r["effort"] == EFFORT and r["benchmark"] == BENCH and r["verdict"] in ("pass", "fail")]
    per: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        per[r["harness"]].append(r)
    num = lambda r, k: float(r[k] or 0)  # noqa: E731
    for h, cell in snapshot["harnesses"].items():
        rs = per.get(h)
        if not rs:
            continue
        rate = by_tasks(rs, lambda r: r["verdict"] == "pass")
        if abs(rate - cell["rate"]) > 5e-5:  # the page rounds the rate to four decimals
            raise SystemExit(f"{h}: the bucket's trials recount to {rate}, the page says {cell['rate']}")
        set_aside = [r for r in rs if r["verdict"] == "fail" and r["verdict_reason"] in SET_ASIDE]
        n = len(rs)
        cell.update({
            "n_answer_key": sum(r["verdict_reason"] == "answer_key" for r in set_aside),
            "n_rule_fail": sum(r["verdict_reason"] == "invalid_rule" for r in set_aside),
            "n_set_aside_pass": sum(num(r, "reward") >= 1 for r in set_aside),
            "n_rule_fail_pass": sum(r["verdict_reason"] == "invalid_rule" and num(r, "reward") >= 1 for r in set_aside),
            "rate_by_reward": by_tasks(rs, lambda r: r["verdict"] == "pass"
                                       or (r in set_aside and num(r, "reward") >= 1)),
            "agent_s_median": statistics.median(num(r, "agent_s") for r in rs),
            "input_per_trial": sum(num(r, "input_tokens") for r in rs) / n,
            "cached_per_trial": sum(num(r, "cached_tokens") for r in rs) / n,
            "output_per_trial": sum(num(r, "output_tokens") for r in rs) / n,
        })
    snapshot["trials_source"] = BUCKET + "trials.csv.gz"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "results" / "leaderboard-snapshot.json"))
    parser.add_argument("--trials-from", help="a folder with index.json and trials.csv.gz from the bucket, "
                                              "added to the snapshot in --out")
    args = parser.parse_args()
    if args.trials_from:
        snapshot = json.load(open(args.out))
        folder = Path(args.trials_from)
        index = json.loads((folder / "index.json").read_text())
        trials_csv = gzip.decompress((folder / "trials.csv.gz").read_bytes()).decode()
    else:
        snapshot = page()
        index = json.loads(get(BUCKET + "index.json"))
        trials_csv = gzip.decompress(get(BUCKET + "trials.csv.gz")).decode()
    add_trial_facts(snapshot, index, trials_csv)
    with open(args.out, "w") as f:
        json.dump(snapshot, f, indent=1)
    print(f"{len(snapshot['harnesses'])} harnesses, board data of {snapshot['generated_at']} -> {args.out}")


if __name__ == "__main__":
    main()
