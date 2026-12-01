# Restate Harness on Terminal-Bench 2.1

This repository runs [Restate Harness](https://github.com/restatedev/agentlib), Restate's durable agent harness, on [Terminal-Bench 2.1](https://github.com/harbor-framework/terminal-bench-2-1) with the [Harness Leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard)'s own code and infrastructure. It compares Restate Harness with the leaderboard's published results for DeepSeek-V4.1-Flash at reasoning effort high. These runs used its version 0.3.1, published on npm as `@restatedev/agentlib`.

## Results

| Harness | Pass rate | 95% interval |
| --- | --- | --- |
| **Restate Harness 0.3.1 (our run)** | **78.2%** | **68–86%** |
| Grok Build | 78.2% | 68–86% |
| Kimi Code | 78.2% | 68–86% |
| Claude Code | 76.2% | 66–84% |
| Codex | 75.9% | 66–84% |
| Antigravity CLI | 75.1% | 65–83% |
| OpenCode | 74.7% | 65–83% |
| fx | 74.7% | 65–83% |
| Qwen Code | 74.3% | 64–82% |
| DeepSeek Harness | 74.0% | 64–82% |
| Pi | 73.2% | 63–81% |
| mini-swe-agent | 72.4% | 62–81% |
| oh-my-pi | 68.2% | 58–77% |
| Hermes Agent | 66.3% | 56–75% |
| OpenClaw | 65.5% | 55–75% |

Terminal-Bench 2.1, 87 tasks with three attempts each, DeepSeek-V4.1-Flash at reasoning effort high. The Restate Harness result comes from our run on December 1, 2026. The other results are the leaderboard's published results of the same day. [RESULTS.md](RESULTS.md) has the costs, times, and per-task results of our runs.

Keep the following in mind when you read these numbers:

- **Restate Harness is not an official leaderboard entry.** We ran the leaderboard's code (Space revision `3eca6ef`, Harbor 0.24.0), sandboxes, model route, and scoring ourselves. To check that our setup matches the leaderboard's, we also ran Pi as the leaderboard runs it, on the same day. It scored 74.7%, against 73.2% on the leaderboard.
- **The intervals overlap.** The Restate Harness interval contains the pass rates of the top eleven harnesses, so read the table as groups rather than as a strict ranking.
- **The Restate Harness prompt tells the model not to look up solutions online.** The leaderboard counts a trial as a fail if its model received the task's reference solution or hidden tests. The other harnesses run with their own prompts, which have no such sentence. In our run of Pi, the model received the answer in 14 of 261 trials, which cost Pi 5.4 points (80.1% without the rule). Part of the Restate Harness lead can come from that sentence; we don't know how often the other harnesses' models looked up answers.
- **Compare costs within our runs, not with the leaderboard.** Our Pi run used 1.25 million tokens per trial, against 0.83 million on the leaderboard, so it cost $0.033 per trial instead of $0.021. Our Pi runs installed Pi's libraries at 1.5.0, from the lockfile in the leaderboard's code at this revision, while the leaderboard's DeepSeek trials ran them at 1.3.0 or 1.4.0. The leaderboard also ran its trials at other times, and another provider served some of them. Within our runs, Restate Harness cost $0.036 per trial, and Pi $0.033.
- **Some trials ran again.** As on the leaderboard, trials whose agent never started because the sandbox failed were left out and run again. We also reran 54 Restate Harness trials after fixing a bug in the sandbox bridge: when a command started a background process, the bridge waited for that process instead of returning.

The [results](results/) hold one line per trial: reward, exception, agent time, model calls, tokens, cost, and the leaderboard's answer-key verdict. They contain no task content or trajectories.

## How Restate Harness runs in the benchmark

The leaderboard runs each harness inside the task's Hugging Face sandbox, and Restate Harness runs there too:

1. Harbor, on your machine, creates the sandbox with the leaderboard's sandbox environment. The leaderboard's meter starts inside it on port 8787. The meter holds the inference token, forwards the agent's model calls to DeepSeek-V4.1-Flash on DeepInfra through Hugging Face's router, enforces the reasoning effort and the model's limits, and records each call.
2. `runner/harness_agent.py` uploads [`agent/`](agent/) into the sandbox, where `install.sh` installs Node.js 24 and the pinned dependencies.
3. `start-cloud.sh` starts two processes in the sandbox: the bridge (`bridge.mjs`), which runs the agent's shell commands and file reads and writes in the task's working directory, and the agent service (`dist/service.js`), which connects to a Restate Cloud environment through an outbound tunnel (`tunnel.mjs`).
4. The runner registers the tunnel's deployment in Restate Cloud and starts the run through the environment's ingress. Restate journals every model call, tool call, and step of the run.
5. When the run finishes, or the task's time limit ends it, the runner removes the deployment, and the leaderboard's verifier grades the container.

The agent ([`agent/src/agent.ts`](agent/src/agent.ts)) is a general coding agent with bash, read_file, write_file, and edit_file tools, and the Restate Harness defaults for code mode, tool search, tool-result previews, and compaction. It runs without sub-agents, with the model's 1,048,576-token context window. The service in this repository is the code that produced the results, without the fault-injection hooks, model providers, and agent variants that these runs didn't use.

## Run the benchmark

You need:

- A Hugging Face account that can create sandboxes and pay for inference, with two tokens: one with write access (`HF_TOKEN`), which creates and cancels the sandboxes, and one with inference access only (`HF_INFERENCE_TOKEN`), which only the meter uses.
- For Restate Harness, a [Restate Cloud](https://restate.dev/cloud) environment: its ID, an API key with the Full role, and its request signing public key.
- Node.js 24 and Python 3.12.

A full run of 87 tasks with three attempts costs about $9 in model calls at DeepInfra's list price, plus the sandboxes' time.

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
   .venv/bin/python runner/export_results.py --out results/restate-harness.jsonl jobs/restate-harness-full-*
   ```

   ```bash
   .venv/bin/python runner/fetch_leaderboard.py && .venv/bin/python runner/report.py
   ```

Export `jobs/pi-full-*` to `results/pi.jsonl` the same way. To rerun trials that ended on an infrastructure failure, run their tasks again with `--tasks`, and export the new job together with the first one.

## Repository layout

| Path | Contents |
| --- | --- |
| `agent/src/` | The agent service: the agent, its tools, the model, and the Restate service that runs one trial. |
| `agent/bridge.mjs`, `tunnel.mjs`, `install.sh`, `start-cloud.sh` | The files that run inside the sandbox. |
| `runner/harness_agent.py` | The Harbor agent that runs Restate Harness in the sandbox with Restate Cloud. |
| `runner/run_harness.py`, `run_pi.py`, `common.py` | The runs, built with the leaderboard's own job configuration. |
| `runner/export_results.py` | Exports a run's trials, with the leaderboard's answer-key detector. |
| `runner/fetch_leaderboard.py`, `report.py` | Saves the leaderboard's results and writes `RESULTS.md`. |
| `results/` | One line per trial for each run, and the leaderboard snapshot. |

## License

MIT. See [LICENSE](LICENSE).
