"""Writes RESULTS.md from the exported trials (results/*.jsonl) and the leaderboard snapshot
(results/leaderboard-snapshot.json):

    python report.py [--out ../RESULTS.md]

Scored as the Harness Leaderboard scores (hlb.scoring.cell): infrastructure failures are left out,
a trial whose model received the task's answer counts as a fail, a task's pass rate averages its
attempts, the benchmark's rate averages the tasks, and the interval is the Wilson interval over the
tasks. Costs are at DeepInfra's list price.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
RUNS = [
    # (column name, results file)
    ("Restate Harness 0.3.1", "restate-harness.jsonl"),
    ("Pi 1.2.0 as the leaderboard runs it", "pi.jsonl"),
]
EXPECTED = 87 * 3


def mean(values) -> float | None:
    values = list(values)
    return sum(values) / len(values) if values else None


def median(values) -> float | None:
    values = list(values)
    return statistics.median(values) if values else None


def wilson(k: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """hlb.scoring.wilson: the leaderboard's interval for a benchmark's rate, k passed tasks of n."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - h) / d), min(1.0, (c + h) / d))


def pct(v: float | None) -> str:
    return "–" if v is None else f"{100 * v:.1f}%"


def span(ci) -> str:
    return "–" if not ci else f"{100 * ci[0]:.0f}–{100 * ci[1]:.0f}%"


def money(v: float | None, digits: int = 4) -> str:
    return "–" if v is None else f"${v:.{digits}f}"


def num(v, fmt="{:.1f}") -> str:
    return "–" if v is None else fmt.format(v)


def load(name: str) -> dict:
    """A run as the leaderboard scores it: its scored trials, by task, and its infrastructure failures."""
    rows = [json.loads(line) for line in open(RESULTS / name) if line.strip()]
    scored = [{**r, "reward": 0.0} if r["answer_key"] == "received" else r for r in rows if not r["infra"]]
    by_task: dict[str, list[dict]] = {}
    for r in scored:
        by_task.setdefault(r["task"], []).append(r)
    return {"scored": scored, "by_task": by_task, "infra": [r for r in rows if r["infra"]]}


def rate(run: dict) -> float | None:
    return mean(mean(t["reward"] for t in ts) for ts in run["by_task"].values())


def aggregate(name: str, run: dict) -> dict:
    d = run["scored"]
    n = len(run["by_task"])
    r = rate(run)
    passed = sum(1 for t in d if t["reward"] >= 1)
    minutes = [(t["agent_seconds"] or 0) / 60 for t in d]
    return {
        "name": name, "scored": f"{len(d)} of {EXPECTED}", "rate": pct(r), "rate_value": r,
        "ci": span(wilson(r * n, n)) if r is not None else "–",
        "solved": f"{sum(1 for ts in run['by_task'].values() if any(t['reward'] >= 1 for t in ts))} of {n}",
        "passed": f"{passed} of {len(d)}",
        "timeouts": str(sum(1 for t in d if t["exception"] == "AgentTimeoutError")),
        "answer_keys": str(sum(1 for t in d if t["answer_key"] == "received")),
        "infra": str(len(run["infra"])),
        "cost_trial": money(mean(t["cost_usd"] for t in d)), "cost_value": mean(t["cost_usd"] for t in d),
        "cost_pass": money(sum(t["cost_usd"] for t in d) / passed if passed else None),
        "min_median": num(median(minutes)), "min_mean": num(mean(minutes)), "min_value": mean(minutes),
        "calls": num(mean(t["model_calls"] for t in d)),
        "tokens": num(mean(t["input_tokens"] + t["output_tokens"] for t in d) / 1e6, "{:.2f}"),
    }


def from_board(name: str, v: dict) -> dict:
    """A column for one harness of the leaderboard snapshot."""
    n = v["n_tasks"]
    return {
        "name": name, "scored": f"{v['n_scored']} of {EXPECTED}", "rate": pct(v["rate"]), "rate_value": v["rate"],
        "ci": span(v["ci"]), "solved": f"{round(v['pass_any3'] * n)} of {n}", "passed": f"{v['n_pass']} of {v['n_scored']}",
        "timeouts": "–", "answer_keys": "–", "infra": str(v["n_infra"]),
        "cost_trial": money(v["cost_per_trial"]), "cost_value": v["cost_per_trial"], "cost_pass": money(v["cost_per_pass"]),
        "min_median": "–", "min_mean": num(v["agent_s_per_trial"] / 60), "min_value": v["agent_s_per_trial"] / 60,
        "calls": num(v["calls_per_trial"]), "tokens": num(v["tokens_per_trial"] / 1e6, "{:.2f}"),
    }


def cell(trials: list[dict] | None) -> str:
    if not trials:
        return "–"
    p = sum(1 for t in trials if t["reward"] >= 1)
    flags = []
    if timeouts := sum(1 for t in trials if t["exception"] == "AgentTimeoutError"):
        flags.append(f"{timeouts} TO")
    if keys := sum(1 for t in trials if t["answer_key"] == "received"):
        flags.append(f"{keys} key")
    minutes = mean((t["agent_seconds"] or 0) / 60 for t in trials)
    return f"{p}/{len(trials)} · {minutes:.1f} min · ${mean(t['cost_usd'] for t in trials):.3f}" + (f" ({', '.join(flags)})" if flags else "")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "RESULTS.md"))
    args = parser.parse_args()
    board = json.load(open(RESULTS / "leaderboard-snapshot.json"))
    runs = [(name, load(file)) for name, file in RUNS]
    ag, pi = (r for _, r in runs)
    rows = [aggregate(name, run) for name, run in runs]
    board_pi = from_board("Pi 1.2.0 on the leaderboard", board["harnesses"]["pi"])
    tasks = sorted(set().union(*(run["by_task"] for _, run in runs)))

    out = ["# Results\n",
           "Restate Harness and Pi on Terminal-Bench 2.1 with DeepSeek-V4.1-Flash at reasoning effort high, run with the "
           "Harness Leaderboard's code and infrastructure on 2026-12-01, next to the leaderboard's published results "
           f"of {board['generated_at'][:10]}. Generated by `runner/report.py` from `results/`.\n"]

    out.append("## Where Restate Harness sits on the leaderboard\n")
    out.append("Our runs are in bold; the others are the leaderboard's published results.\n")
    out.append("| Harness | Pass rate | 95% interval | Cost per trial | Agent minutes per trial, mean |")
    out.append("| --- | --- | --- | --- | --- |")
    entries = [(v["rate"], v["display"], span(v["ci"]), v["cost_per_trial"], v["agent_s_per_trial"] / 60, False)
               for v in board["harnesses"].values()]
    for row in rows:
        entries.append((row["rate_value"], row["name"], row["ci"], row["cost_value"], row["min_value"], True))
    for r, name, ci, c, m, ours in sorted(entries, key=lambda e: (-e[0], e[1])):
        out.append(f"| {f'**{name} (our run)**' if ours else name} | {pct(r)} | {ci} | {money(c)} | {num(m)} |")
    out.append(f"\nOur run of Pi as the leaderboard runs it scored {rows[1]['rate']}, against {board_pi['rate']} on the "
               "leaderboard, so our setup reproduces the leaderboard's pass rate. It does not reproduce its costs: our "
               f"Pi used {rows[1]['tokens']} million tokens per trial against {board_pi['tokens']} million, and cost "
               f"{rows[1]['cost_trial']} per trial against {board_pi['cost_trial']}. Compare costs within our runs, not "
               "against the leaderboard.\n")

    out.append("## Our runs\n")
    cols = rows + [board_pi]
    measures = [
        ("Trials scored", "scored"), ("Pass rate, mean over tasks", "rate"), ("95% interval (Wilson, over tasks)", "ci"),
        ("Tasks solved at least once", "solved"), ("Trials passed", "passed"), ("Agent timeouts", "timeouts"),
        ("Received the task's answer (counted as a fail)", "answer_keys"),
        ("Infrastructure failures, left out and run again", "infra"),
        ("Cost per trial", "cost_trial"), ("Cost per passed trial", "cost_pass"),
        ("Agent minutes per trial, median", "min_median"), ("Agent minutes per trial, mean", "min_mean"),
        ("Model calls per trial, mean", "calls"), ("Tokens per trial (millions)", "tokens"),
    ]
    out.append("| Measure | " + " | ".join(c["name"] for c in cols) + " |")
    out.append("| --- " * (len(cols) + 1) + "|")
    for label, key in measures:
        out.append(f"| {label} | " + " | ".join(c[key] for c in cols) + " |")
    common = sorted(set(ag["by_task"]) & set(pi["by_task"]))
    diffs = [mean(t["reward"] for t in ag["by_task"][n]) - mean(t["reward"] for t in pi["by_task"][n]) for n in common]
    better, worse = sum(1 for d in diffs if d > 0), sum(1 for d in diffs if d < 0)
    out.append(f"\nAgainst our run of Pi, on the {len(common)} tasks both have scored attempts for, "
               f"Restate Harness does better on {better} tasks, worse on {worse}, and the same on {len(common) - better - worse}.\n")

    out.append("## Results per task\n")
    out.append("Each cell: passed attempts out of scored attempts · mean agent minutes · mean cost per attempt; "
               "TO = agent timeouts, key = received the task's answer (counted as a fail).\n")
    out.append("| Task | " + " | ".join(name for name, _ in RUNS) + " |")
    out.append("| --- " * (len(RUNS) + 1) + "|")
    for task in tasks:
        out.append("| " + " | ".join([f"`{task}`"] + [cell(run["by_task"].get(task)) for _, run in runs]) + " |")
    Path(args.out).write_text("\n".join(out) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
