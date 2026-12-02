"""Writes RESULTS.md from the exported trials (results/*.jsonl) and the leaderboard snapshot
(results/leaderboard-snapshot.json):

    python report.py [--out ../RESULTS.md]

Scored as the Harness Leaderboard scores: each trial's outcome comes from hlb.scoring.outcome
(export_results.py), infrastructure failures are left out, a task's pass rate averages its attempts,
the benchmark's rate averages the tasks, and the interval is the Wilson interval over the tasks
(hlb.scoring.cell). Costs are at the leaderboard's price for the model (hlb.config.board_price), as the
leaderboard's own costs are.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
RUNS = [
    # (column name, results file)
    ("Restate Harness 0.4.0", "restate-harness.jsonl"),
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
    return "–" if v is None else f"\\${v:.{digits}f}"  # \$: a bare $ pair reads as math in some renderers


def num(v, fmt="{:.1f}") -> str:
    return "–" if v is None else fmt.format(v)


def load(name: str) -> dict:
    """A run as the leaderboard scores it (each trial's outcome from hlb.scoring.outcome): its scored
    trials, by task, and its infrastructure failures, which are left out."""
    rows = [json.loads(line) for line in open(RESULTS / name) if line.strip()]
    # reward: the leaderboard's grade. verifier_reward: the same, except that a trial whose model received the
    # task's answer keeps the verifier's grade, for the pass rate before that deduction.
    scored = [{**r, "reward": 1.0 if r["outcome"] == "pass" else 0.0,
               "verifier_reward": (1.0 if r["reward"] >= 1 else 0.0) if r["answer_key"] == "received"
               else (1.0 if r["outcome"] == "pass" else 0.0)}
              for r in rows if r["outcome"] in ("pass", "fail")]
    by_task: dict[str, list[dict]] = {}
    for r in scored:
        by_task.setdefault(r["task"], []).append(r)
    return {"scored": scored, "by_task": by_task, "infra": [r for r in rows if r["outcome"] == "infra"]}


def rate(run: dict, key: str = "reward") -> float | None:
    """The pass rate: the mean over tasks of each task's mean over its attempts. With key="verifier_reward",
    the rate before the deduction for received answers."""
    return mean(mean(t[key] for t in ts) for ts in run["by_task"].values())


def aggregate(name: str, run: dict) -> dict:
    d = run["scored"]
    n = len(run["by_task"])
    r = rate(run)
    passed = sum(1 for t in d if t["reward"] >= 1)
    minutes = [(t["agent_seconds"] or 0) / 60 for t in d]
    raw = rate(run, "verifier_reward")
    keyed = [t for t in d if t["answer_key"] == "received"]
    return {
        "name": name, "scored": f"{len(d)} of {EXPECTED}", "rate": pct(r), "rate_value": r,
        "ci": span(wilson(r * n, n)) if r is not None else "–",
        "solved": f"{sum(1 for ts in run['by_task'].values() if any(t['reward'] >= 1 for t in ts))} of {n}",
        "passed": f"{passed} of {len(d)}",
        "timeouts": str(sum(1 for t in d if t["exception"] == "AgentTimeoutError")),
        "answer_keys": str(len(keyed)), "rule_fails": "–",
        "keys_passed": str(sum(1 for t in keyed if t["verifier_reward"] >= 1)),
        "rate_raw": pct(raw), "deduction": f"{100 * (raw - r):.1f} points" if r is not None else "–",
        "infra": str(len(run["infra"])),
        "cost_trial": money(mean(t["cost_usd"] for t in d)), "cost_value": mean(t["cost_usd"] for t in d),
        "cost_pass": money(sum(t["cost_usd"] for t in d) / passed if passed else None),
        "min_median": num(median(minutes)), "min_mean": num(mean(minutes)), "min_value": median(minutes),
        "calls": num(mean(t["model_calls"] for t in d)),
        "tokens": num(mean(t["input_tokens"] + t["output_tokens"] for t in d) / 1e6, "{:.2f}"),
        **split(mean(t["input_tokens"] for t in d), mean(t["cached_tokens"] for t in d), mean(t["output_tokens"] for t in d)),
    }


def split(inp: float, cached: float, output: float) -> dict:
    """The tokens per trial by kind: input in millions, the cached share of the input, output in thousands."""
    return {"input": num(inp / 1e6, "{:.2f}"), "cached": pct(cached / inp), "output": num(output / 1e3)}


def from_board(name: str, v: dict) -> dict:
    """A column for one harness of the leaderboard snapshot, with the facts fetch_leaderboard.py adds from the
    leaderboard's trials."""
    n = v["n_tasks"]
    return {
        "name": name, "scored": f"{v['n_scored']} of {EXPECTED}", "rate": pct(v["rate"]), "rate_value": v["rate"],
        "ci": span(v["ci"]), "solved": f"{round(v['pass_any3'] * n)} of {n}", "passed": f"{v['n_pass']} of {v['n_scored']}",
        "timeouts": "–", "answer_keys": str(v["n_answer_key"]), "rule_fails": str(v["n_rule_fail"]),
        "keys_passed": str(v["n_set_aside_pass"]), "rate_raw": pct(v["rate_by_reward"]),
        "deduction": f"{100 * (v['rate_by_reward'] - v['rate']):.1f} points",
        "infra": str(v["n_infra"]),
        "cost_trial": money(v["cost_per_trial"]), "cost_value": v["cost_per_trial"], "cost_pass": money(v["cost_per_pass"]),
        "min_median": num(v["agent_s_median"] / 60), "min_mean": num(v["agent_s_per_trial"] / 60),
        "min_value": v["agent_s_median"] / 60,
        "calls": num(v["calls_per_trial"]), "tokens": num(v["tokens_per_trial"] / 1e6, "{:.2f}"),
        **split(v["input_per_trial"], v["cached_per_trial"], v["output_per_trial"]),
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
    minutes = median((t["agent_seconds"] or 0) / 60 for t in trials)
    return f"{p}/{len(trials)} · {minutes:.1f} min · \\${mean(t['cost_usd'] for t in trials):.3f}" + (f" ({', '.join(flags)})" if flags else "")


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
           "Restate Harness 0.4.0 and Pi 1.2.0 on Terminal-Bench 2.1 with DeepSeek-V4.1-Flash at reasoning effort high, run "
           "with the Harness Leaderboard's code on 2026-12-01, next to the leaderboard's published results of "
           f"{board['generated_at'][:10]}. Costs are at the leaderboard's price for the model, and times are medians of the "
           "agent's execution time; [README.md](README.md#how-we-computed-the-numbers) explains each number. Generated by "
           "`runner/report.py` from `results/`.\n"]

    out.append("## Where Restate Harness sits on the leaderboard\n")
    out.append("Our runs are in bold; the others are the leaderboard's published results.\n")
    out.append("| Harness | Pass rate | 95% interval | Cost per trial | Agent minutes per trial, median |")
    out.append("| --- | --- | --- | --- | --- |")
    entries = [(v["rate"], v["display"], v["ci"], v["cost_per_trial"], v["agent_s_median"] / 60, False,
                v["tokens_per_trial"] / 1e6) for v in board["harnesses"].values()]
    for row, (_, run) in zip(rows, runs):
        n = len(run["by_task"])
        entries.append((row["rate_value"], row["name"], wilson(row["rate_value"] * n, n), row["cost_value"], row["min_value"],
                        True, mean(t["input_tokens"] + t["output_tokens"] for t in run["scored"]) / 1e6))
    entries.sort(key=lambda e: (-e[0], e[1]))
    for r, name, ci, c, m, ours, _ in entries:
        out.append(f"| {f'**{name} (our run)**' if ours else name} | {pct(r)} | {span(ci)} | {money(c)} | {num(m)} |")
    with open(RESULTS / "comparison.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["harness", "source", "pass_rate", "ci_low", "ci_high", "median_agent_minutes", "cost_per_trial_usd",
                    "tokens_per_trial_millions"])
        for r, name, ci, c, m, ours, tok in entries:
            w.writerow([name, "our run" if ours else "leaderboard", f"{100 * r:.1f}", f"{100 * ci[0]:.1f}", f"{100 * ci[1]:.1f}",
                        f"{m:.1f}", f"{c:.4f}", f"{tok:.2f}"])
    out.append(f"\nCompare our two runs with each other. Our setup reproduces the leaderboard's pass rate for Pi "
               f"({rows[1]['rate']} against {board_pi['rate']}) but not its costs and times, and nobody read our trials as the "
               "leaderboard reads its flagged passes; [README.md](README.md#how-to-read-the-comparison) explains both.\n")

    out.append("## Our runs\n")
    cols = rows + [board_pi]
    measures = [
        ("Trials scored", "scored"), ("Pass rate, mean over tasks", "rate"),
        ("Pass rate before the answer and rule fails", "rate_raw"), ("Deduction for the answer and rule fails", "deduction"),
        ("95% interval (Wilson, over tasks)", "ci"),
        ("Tasks solved at least once", "solved"), ("Trials passed", "passed"), ("Agent timeouts", "timeouts"),
        ("Received the task's answer (counted as a fail)", "answer_keys"),
        ("Counted as a fail by a rule after a reading of the trial", "rule_fails"),
        ("Of these, passed by the verifier", "keys_passed"),
        ("Infrastructure failures, left out and run again", "infra"),
        ("Cost per trial", "cost_trial"), ("Cost per passed trial", "cost_pass"),
        ("Agent minutes per trial, median", "min_median"),
        ("Model calls per trial, mean", "calls"), ("Tokens per trial (millions)", "tokens"),
        ("Input tokens per trial (millions)", "input"), ("Cached share of the input", "cached"),
        ("Output tokens per trial (thousands)", "output"),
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

    out.append("## Answer lookups\n")
    out.append("Terminal-Bench's tasks and reference solutions are public. The leaderboard's detector "
               "(`hlb.answer_keys`) flags a trial whose model received the task's reference solution or hidden tests, "
               "and the trial counts as a fail even if the verifier passed it. The deduction is the difference between "
               "the pass rate as the verifier graded the trials and the pass rate with that rule.\n")
    out.append("| Run | Received the answer | Of these, passed by the verifier | Pass rate before the deduction | "
               "Pass rate | Deduction | Tasks |")
    out.append("| --- | --- | --- | --- | --- | --- | --- |")
    for (name, run), row in zip(runs, rows):
        names: dict[str, int] = {}
        for t in run["scored"]:
            if t["answer_key"] == "received":
                names[t["task"]] = names.get(t["task"], 0) + 1
        listed = ", ".join(f"`{n}`" + (f" ({c})" if c > 1 else "") for n, c in sorted(names.items())) or "–"
        out.append(f"| {name} | {row['answer_keys']} of {len(run['scored'])} | {row['keys_passed']} | "
                   f"{row['rate_raw']} | {row['rate']} | {row['deduction']} | {listed} |")
    out.append("")
    v = board["harnesses"]["pi"]
    lost = {h: x["rate_by_reward"] - x["rate"] for h, x in board["harnesses"].items()}
    low, high = min(lost, key=lost.get), max(lost, key=lost.get)
    out.append(f"On the leaderboard, the model received the answer in {v['n_answer_key']} of Pi's trials, and a rule "
               f"counts {v['n_rule_fail']} more as fails after a reading of the trial. The verifier passed "
               f"{v['n_set_aside_pass']} of these, so Pi scored {board_pi['rate_raw']} before these fails and "
               f"{board_pi['rate']} with them, a deduction of {board_pi['deduction']}. Across the leaderboard's "
               f"harnesses on this model, the deduction ranges from {100 * lost[low]:.1f} points "
               f"({board['harnesses'][low]['display']}) to {100 * lost[high]:.1f} points "
               f"({board['harnesses'][high]['display']}).\n")

    out.append("## Results per task\n")
    out.append("Each cell: passed attempts out of scored attempts · median agent minutes · mean cost per attempt; "
               "TO = agent timeouts, key = received the task's answer (counted as a fail).\n")
    out.append("| Task | " + " | ".join(name for name, _ in RUNS) + " |")
    out.append("| --- " * (len(RUNS) + 1) + "|")
    for task in tasks:
        out.append("| " + " | ".join([f"`{task}`"] + [cell(run["by_task"].get(task)) for _, run in runs]) + " |")
    Path(args.out).write_text("\n".join(out) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
