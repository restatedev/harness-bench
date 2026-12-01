"""Runs Pi 1.2.0 on Terminal-Bench 2.1 with the Harness Leaderboard's code: Harbor 0.24.0,
Hugging Face sandboxes, the in-sandbox meter and the Hugging Face router to DeepInfra, with the
leaderboard's settings for DeepSeek-V4.1-Flash at effort high (the model's 1,048,576-token window,
its 393,216-token longest reply and image input). The env file holds HF_TOKEN and
HF_INFERENCE_TOKEN.

    python run_pi.py --env-file ../.env --tasks @tasks.txt [--attempts 3] [--concurrency 24] [--label full]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # common, also under python -I

from common import load_env, read_tasks, job_config, run_job


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--env-file", required=True)
    p.add_argument("--tasks", required=True, help="comma-separated task names, or @file with one per line")
    p.add_argument("--attempts", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=10)
    p.add_argument("--label", default="run")
    args = p.parse_args()
    load_env(args.env_file, ("HF_TOKEN", "HF_INFERENCE_TOKEN"))
    tasks = read_tasks(args.tasks)
    cfg, job_name, run_label = job_config("pi", args.label, tasks, args.attempts, args.concurrency)
    print(f"== {job_name}: {len(tasks)} tasks x {args.attempts} attempts, {cfg['n_concurrent_trials']} at once", flush=True)
    run_job(cfg, job_name, run_label)


if __name__ == "__main__":
    main()
