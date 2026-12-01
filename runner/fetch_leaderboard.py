"""Save the Harness Leaderboard's current Terminal-Bench 2.1 results for one model and effort.

    python fetch_leaderboard.py [--out ../results/leaderboard-snapshot.json]

The board's page (harness-hub/harness-leaderboard on Hugging Face) embeds its data as JSON in a
<script id="hlb-data"> tag. This keeps, per harness, the Terminal-Bench 2.1 cell the board
computes (hlb.scoring.cell: rate = mean over tasks of each task's pass rate, ci = Wilson interval
over the tasks) and the harness's display name and version.
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path

URL = "https://harness-hub-harness-leaderboard.hf.space/"
MODEL = "deepseek-ai/DeepSeek-V4.1-Flash"
EFFORT = "high"
BENCH = "terminal-bench-2.1"
KEEP = ("n_trials", "n_scored", "n_pass", "n_infra", "n_tasks", "rate", "ci", "pass_any3", "cost_per_trial",
        "cost_per_pass", "tokens_per_trial", "calls_per_trial", "model_s_per_trial", "agent_s_per_trial")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "results" / "leaderboard-snapshot.json"))
    args = parser.parse_args()
    req = urllib.request.Request(URL, headers={"User-Agent": "harness-bench"})
    html = urllib.request.urlopen(req, timeout=60).read().decode()
    m = re.search(r'<script[^>]*id="hlb-data"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise SystemExit("no hlb-data script on the page")
    data = json.loads(m.group(1))
    cells = data["leaderboard"][MODEL]["stages"]["full"]["efforts"][EFFORT]["harnesses"]
    names = data["config"]["harnesses"]
    out = {
        "source": URL, "generated_at": data["generated_at"], "version": data["version"],
        "model": MODEL, "effort": EFFORT, "benchmark": BENCH,
        "served": data["leaderboard"][MODEL]["stages"]["full"]["efforts"][EFFORT].get("served"),
        "harnesses": {
            h: {"display": names.get(h, {}).get("display", h), "version": "/".join(v.get("versions") or []),
                **{k: v["benchmarks"][BENCH].get(k) for k in KEEP}}
            for h, v in cells.items() if BENCH in v.get("benchmarks", {})
        },
    }
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
    print(f"{len(out['harnesses'])} harnesses, board data of {out['generated_at']} -> {args.out}")


if __name__ == "__main__":
    main()
