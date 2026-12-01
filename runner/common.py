"""What run_harness.py and run_pi.py share: settings from the env file, the leaderboard's run
record and Harbor job config, and the job's run and clean-up.

The run record is built as Joel Niklaus's workshop runner builds one (aidev-harness-workshop,
packages/aidev-lb/src/aidev_lb/trial.py build_run), on the model's reference provider (DeepInfra),
and the job config comes from hlb.worker.harbor_job_config, the function the leaderboard's own
workers call. Harbor runs on this machine; the sandboxes, the meter and the model calls run on
Hugging Face, billed to the account that owns the tokens:
- HF_TOKEN (write) creates, watches and cancels the sandboxes;
- HF_INFERENCE_TOKEN (inference only) goes to each sandbox's meter in a file it deletes before
  the agent starts; no harness sees it.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
JOBS = HERE.parent / "jobs"
MODEL = "deepseek-ai/DeepSeek-V4.1-Flash"
BENCH = "terminal-bench-2.1"


def load_env(path: str, names: tuple[str, ...]) -> None:
    for line in open(path):
        m = re.match(r"\s*(?:export\s+)?([A-Z_]+)\s*=\s*['\"]?([^'\"\s#]+)", line)
        if m and m.group(1) in names:
            os.environ[m.group(1)] = m.group(2)
    missing = [k for k in names if not os.environ.get(k)]
    if missing:
        sys.exit(f"missing in {path}: {', '.join(missing)}")
    if os.environ["HF_TOKEN"] == os.environ["HF_INFERENCE_TOKEN"]:
        sys.exit("HF_TOKEN and HF_INFERENCE_TOKEN must differ")
    for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "DEEPINFRA_API_KEY", "AI_GATEWAY_API_KEY"):
        os.environ.pop(k, None)


def read_tasks(spec: str) -> list[str]:
    """Comma-separated task names, or @file with one per line."""
    names = open(spec[1:]).read().split() if spec.startswith("@") else spec.split(",")
    return [t.strip() for t in names if t.strip()]


def job_config(prefix: str, label: str, tasks: list[str], attempts: int, concurrency: int) -> tuple[dict[str, Any], str, str]:
    """The leaderboard's Harbor job config for Pi on Terminal-Bench 2.1 at effort high, the job's
    name and the run's sandbox label. Sets the run's dummy key (HLB_SANDBOX_KEY) in the environment."""
    from huggingface_hub import HfApi

    from hlb import config
    from hlb.worker import hand_out_sandbox_key, harbor_job_config

    # The leaderboard's code looks up and cancels sandboxes in the namespace of config.OWNER.
    config.OWNER = HfApi(token=os.environ["HF_TOKEN"]).whoami()["name"]
    run_id = f"{prefix}-{label}-{uuid.uuid4().hex[:8]}"
    ref = config.models()[MODEL]["default_provider"]
    run = {"run_id": run_id, "run_key": "", "model": MODEL, "provider": ref, "reasoning_effort": "high",
           "benchmark_setups": {b: config.benchmark_setup(b) for b in config.benchmarks()},
           "route": config.route(MODEL, ref), "model_limits": config.model_limits(MODEL, ref),
           "meter_settings": config.meter_settings(MODEL, ref), "npm_before": {}, "providers": {}}
    hand_out_sandbox_key(run_id, os.environ)
    run_label = config.label_value(run_id)
    job_name = f"{prefix}-{label}-{time.strftime('%Y%m%d-%H%M')}"
    labels = {"hlb-run": run_label, "hlb-bench": BENCH}
    cfg = harbor_job_config(run, BENCH, ["pi"], tasks, attempts, job_name, JOBS, labels, concurrency=concurrency)
    return cfg, job_name, run_label


def run_job(cfg: dict[str, Any], job_name: str, run_label: str, clean_up: Callable[[], None] | None = None) -> None:
    """Runs the Harbor job; on exit, cancels any sandbox left with the run's label."""
    from harbor.job import Job
    from harbor.models.job.config import JobConfig

    from hlb import bucket

    async def go() -> None:
        job = await Job.create(JobConfig.model_validate(cfg))
        await job.run()

    try:
        asyncio.run(go())
    finally:
        try:
            left = bucket.cancel_jobs({"hlb-run": run_label})
            if left:
                print(f"cancelled {len(left)} sandboxes left with label {run_label}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"could not check for leftover sandboxes: {type(e).__name__}", flush=True)
        if clean_up:
            clean_up()
    print(f"== done: {JOBS / job_name}", flush=True)
