# Restate Harness on Terminal-Bench 2.1

This repository runs [Restate Harness](https://github.com/restatedev/harness), Restate's durable agent harness, on [Terminal-Bench 2.1](https://github.com/harbor-framework/terminal-bench-2-1) with the [Harness Leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard)'s own code and infrastructure, and compares it with the harnesses on the leaderboard. Restate Harness isn't an official leaderboard entry: we ran it ourselves.

## Results

Restate Harness 0.4.0 passes 75.5% of the tasks with DeepSeek-V4.1-Flash at reasoning effort high, level with Pi run with the same setup on the same day (75.1%), and within the leaderboard's range of 65.5% to 78.2%. It costs \$0.030 per trial against \$0.026 for Pi, and its median trial takes 4.3 minutes against 4.4.

| Harness | Pass rate | 95% interval |
| --- | --- | --- |
| Grok Build | 78.2% | 68–86% |
| Kimi Code | 78.2% | 68–86% |
| Claude Code | 76.2% | 66–84% |
| Codex | 75.9% | 66–84% |
| **Restate Harness 0.4.0 (our run)** | **75.5%** | **65–83%** |
| Antigravity CLI | 75.1% | 65–83% |
| **Pi (our run)** | **75.1%** | **65–83%** |
| OpenCode | 74.7% | 65–83% |
| fx | 74.7% | 65–83% |
| Qwen Code | 74.3% | 64–82% |
| DeepSeek Harness | 74.0% | 64–82% |
| Pi | 73.2% | 63–81% |
| mini-swe-agent | 72.4% | 62–81% |
| oh-my-pi | 68.2% | 58–77% |
| Hermes Agent | 66.3% | 56–75% |
| OpenClaw | 65.5% | 55–75% |

*Terminal-Bench 2.1, 87 tasks with three attempts each, DeepSeek-V4.1-Flash at reasoning effort high. The results in bold come from our runs on December 1, 2026. The others are the leaderboard's published results of the same day (release 0.1.12).*

Read the table as groups rather than as a ranking. With 87 tasks, each interval spans about 18 points, and the Restate Harness interval contains the pass rate of every harness on the leaderboard. Against our run of Pi, Restate Harness did better on 17 tasks, worse on 15, and the same on 55. [RESULTS.md](RESULTS.md) has the costs, times, tokens, and results per task.

## What we ran

- **Benchmark and model:** all 87 tasks of Terminal-Bench 2.1, three attempts each, with DeepSeek-V4.1-Flash at reasoning effort high, served by DeepInfra through Hugging Face's router.
- **Infrastructure:** the leaderboard's code at Space revision `3eca6ef` (Harbor 0.24.0), its Hugging Face sandboxes, and its in-sandbox model meter, on December 1, 2026.
- **Restate Harness 0.4.0:** runs inside each task's sandbox, as the leaderboard runs the other harnesses, and journals every model call, tool call, and step to Restate Cloud. It uses its defaults for code mode, tool search, tool-result previews, and compaction, no sub-agents, and the model's 1,048,576-token context window.
- **The agent's prompt:** Restate Harness is a library, so we wrote the agent ourselves. We kept its prompt short and generic on purpose ([`agent/src/agent.ts`](agent/src/agent.ts)): it says nothing specific to Terminal-Bench. We did not tune Restate Harness itself: it runs with its defaults, except for higher caps on steps and tool calls, which its defaults size for chat turns.
- **Pi 1.2.0 as the leaderboard runs it:** with its own prompt, to check that our setup reproduces the leaderboard's.
- **Who ran it:** Claude, in Claude Code, set up and ran the benchmark and did the analysis in this repository; we reviewed the results.

## How we computed the numbers

- **Outcome of a trial:** from the leaderboard's code (`hlb.scoring.outcome`). A trial whose model received the task's reference solution or hidden tests is a fail, even if the verifier passed it (`hlb.answer_keys`). Infrastructure failures, such as a sandbox that failed or a model call the provider didn't answer, are left out and run again: 5 Restate Harness trials and 4 Pi trials.
- **Pass rate and interval:** the mean over tasks of each task's share of passed attempts, and the Wilson 95% interval over the 87 tasks (`hlb.scoring.cell`).
- **Cost per trial:** the meter's input, cached input, and output tokens at the leaderboard's price for the model, \$0.13, \$0.002, and \$0.59 per million tokens (`hlb.config.board_price`), averaged over the scored trials.
- **Time:** the median of the agent's execution time over the scored trials.

Rebuilding each trial's facts as the leaderboard's worker does and scoring them with its outcome rule and cell function gives the same numbers. One adjustment applies to both harnesses: when Hugging Face's Sandbox API reported a sandbox as paused or in error, the trial counts as an infrastructure failure (`runner/export_results.py`). It doesn't change Restate Harness's pass rate.

## How to read the comparison

Compare our two runs most closely with each other. Our setup differs from the leaderboard's in three ways:

- **Costs and times.** Our Pi run reproduced the leaderboard's pass rate (75.1% against 73.2%), but not its costs and times: it used 1.25 million tokens per trial against 0.83 million, cost \$0.026 per trial against \$0.021, and its median trial took 4.4 minutes against 5.9. The extra cost comes from long trials. In 30 of our Pi trials, a model call exceeded 111,000 input tokens, against 7 on the leaderboard; a long trial costs \$0.09 to \$0.10 in both, and the other trials \$0.018 to \$0.019. 216 of the leaderboard's 261 Pi trials come from its run of October 20, 2026, which gave Pi a fallback context window instead of the model's, and in which no call exceeded 111,000 tokens. We measured this from the meter logs the leaderboard publishes for each trial.
- **Readings.** The leaderboard's cheating scan reads each trial's ATIF trajectory, and a person reads the passes it flags. On this model, those readings turned 2 to 25 passes per harness into fails, 14 for Pi. Nobody read our trials, and Restate Harness writes no ATIF trajectory, so our runs carry only the answer-key detector's fails.
- **Answer lookups.** Terminal-Bench's tasks and reference solutions are public, and like Pi's prompt, the Restate Harness prompt doesn't tell the model not to look up solutions. The model received the answer in 9 of 261 Restate Harness trials and in 14 of 261 Pi trials. Without that rule, Restate Harness would score 78.2% and Pi 80.5%.

## How Restate Harness runs in the benchmark

The leaderboard runs each harness inside the task's Hugging Face sandbox, and Restate Harness runs there too:

1. Harbor, on your machine, creates the sandbox with the leaderboard's sandbox environment. The leaderboard's meter starts inside it on port 8787. The meter holds the inference token, forwards the agent's model calls to DeepSeek-V4.1-Flash on DeepInfra through Hugging Face's router, enforces the reasoning effort and the model's limits, and records each call.
2. `runner/harness_agent.py` uploads [`agent/`](agent/) into the sandbox, where `install.sh` installs Node.js 24 and the pinned dependencies.
3. `start-cloud.sh` starts two processes in the sandbox: the bridge (`bridge.mjs`), which runs the agent's shell commands and file reads and writes in the task's working directory, and the agent service (`dist/service.js`), which connects to a Restate Cloud environment through an outbound tunnel (`tunnel.mjs`).
4. The runner registers the tunnel's deployment in Restate Cloud and starts the run through the environment's ingress. Restate journals every model call, tool call, and step of the run. Every minute, the runner also checks that the sandbox is still alive; the reruns had this check, the first run didn't.
5. When the run finishes, or the task's time limit ends it, the runner removes the deployment, and the leaderboard's verifier grades the container.

The agent ([`agent/src/agent.ts`](agent/src/agent.ts)) is a general coding agent with bash, read_file, write_file, and edit_file tools.

## Run the benchmark

You need:

- A Hugging Face account that can create sandboxes and pay for inference, with two tokens: one with write access (`HF_TOKEN`), which creates and cancels the sandboxes, and one with inference access only (`HF_INFERENCE_TOKEN`), which only the meter uses.
- For Restate Harness, a [Restate Cloud](https://restate.dev/cloud) environment: its ID, an API key with the Full role, and its request signing public key.
- Node.js 24 and Python 3.12.

At the leaderboard's price, the model calls of a full run cost about \$8 for Restate Harness and \$7 for Pi, plus the sandboxes' time. DeepInfra bills at its own list price (\$0.20, \$0.006, and \$0.60 per million tokens), which comes to about \$10 and \$9.

1. Configure your tokens:

   ```bash
   cp .env.example .env
   ```

2. Build the agent:

   ```bash
   cd agent && npm ci && npm run build && cd ..
   ```

3. Install the leaderboard's code at the pinned revision:

   ```bash
   python3.12 -m venv .venv && .venv/bin/pip install -r runner/requirements.txt
   ```

4. Run Restate Harness and Pi. Harbor writes each job to `jobs/`:

   ```bash
   .venv/bin/python runner/run_harness.py --env-file .env --tasks @runner/tasks.txt --attempts 3 --concurrency 24 --label full
   ```

   ```bash
   .venv/bin/python runner/run_pi.py --env-file .env --tasks @runner/tasks.txt --attempts 3 --concurrency 24 --label full
   ```

5. Export each run's trials, fetch the leaderboard's current results, and write `RESULTS.md`:

   ```bash
   .venv/bin/python runner/export_results.py --harness restate-harness --out results/restate-harness.jsonl jobs/restate-harness-full-*
   ```

   ```bash
   .venv/bin/python runner/fetch_leaderboard.py && .venv/bin/python runner/report.py
   ```

Export `jobs/pi-full-*` to `results/pi.jsonl` the same way, with `--harness pi`. To rerun the trials that the leaderboard's rules call infrastructure failures (`"outcome": "infra"` in the export), run their tasks again with `--tasks`, and export the new job together with the first one. The report leaves the infrastructure failures out.

## Repository layout

| Path | Contents |
| --- | --- |
| `agent/src/` | The agent service: the agent, its tools, the model, and the Restate service that runs one trial. |
| `agent/bridge.mjs`, `tunnel.mjs`, `install.sh`, `start-cloud.sh` | The files that run inside the sandbox. |
| `runner/harness_agent.py` | The Harbor agent that runs Restate Harness in the sandbox with Restate Cloud. |
| `runner/run_harness.py`, `run_pi.py`, `common.py` | The runs, built with the leaderboard's own job configuration. |
| `runner/export_results.py` | Exports a run's trials, with each trial's outcome by the leaderboard's own rules and answer-key detector. |
| `runner/fetch_leaderboard.py`, `report.py` | Saves the leaderboard's results with facts from its per-trial results, and writes `RESULTS.md`. |
| `results/` | One line per trial for each run (no task content or trajectories), and the leaderboard snapshot. |

## License

MIT. See [LICENSE](LICENSE).
