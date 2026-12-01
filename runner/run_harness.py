"""Runs Restate Harness on Terminal-Bench 2.1 in the Harness Leaderboard's Hugging Face sandboxes, with its
journals in a Restate Cloud environment (harness_agent.RestateHarnessCloud). The job is the
leaderboard's own job for Pi, with Restate Harness as the agent.

The env file holds HF_TOKEN, HF_INFERENCE_TOKEN, and the Restate Cloud environment:
RESTATE_ENV_ID, RESTATE_AUTH_TOKEN (an API key with the Full role, which the tunnel needs) and
RESTATE_PUBLIC_KEY (the environment's request signing key). On exit, any deployment this run
registered and did not remove is removed; other runs' deployments are left alone.

    python run_harness.py --env-file ../.env --tasks @tasks.txt [--attempts 3] [--concurrency 24] [--label full]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # common and the agents, also under python -I

from common import load_env, read_tasks, job_config, run_job


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--env-file", required=True)
    p.add_argument("--tasks", required=True, help="comma-separated task names, or @file with one per line")
    p.add_argument("--attempts", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=10)
    p.add_argument("--label", default="run")
    args = p.parse_args()
    load_env(args.env_file, ("HF_TOKEN", "HF_INFERENCE_TOKEN", "RESTATE_ENV_ID", "RESTATE_AUTH_TOKEN", "RESTATE_PUBLIC_KEY"))
    tasks = read_tasks(args.tasks)
    cfg, job_name, run_label = job_config("restate-harness", args.label, tasks, args.attempts, args.concurrency)
    cfg["agents"] = [{"import_path": "harness_agent:RestateHarnessCloud", "model_name": "deepseek-ai/DeepSeek-V4.1-Flash:deepinfra"}]
    print(f"== {job_name}: {len(tasks)} tasks x {args.attempts} attempts, {cfg['n_concurrent_trials']} at once", flush=True)

    def remove_deployments() -> None:
        try:
            import httpx

            from harness_agent import REGISTERED, auth, cloud_urls

            admin, _ = cloud_urls()
            left = sorted(REGISTERED)
            for deployment_id in left:
                httpx.delete(f"{admin}/deployments/{deployment_id}?force=true", headers=auth(), timeout=60)
            if left:
                print(f"removed {len(left)} of this run's deployments left in Restate Cloud", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"could not remove this run's leftover deployments: {type(e).__name__}", flush=True)

    run_job(cfg, job_name, run_label, remove_deployments)


if __name__ == "__main__":
    main()
