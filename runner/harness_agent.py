"""A Harbor agent that runs Restate Harness inside the Harness Leaderboard's Hugging Face sandbox, as the
leaderboard runs its harnesses, with the agent's journal in a Restate Cloud environment.

Per trial:
- setup, in the sandbox: install.sh puts Node.js 24 and the agent's pinned dependencies in place;
- run, in the sandbox: start-cloud.sh starts the bridge (bridge.mjs), which runs the agent's
  commands and file reads and writes in the task's workdir, and the agent service behind an
  outbound tunnel to Restate Cloud (tunnel.mjs). The service is named BenchAgent_<trial>, so
  concurrent sandboxes never receive each other's runs;
- run, from this Harbor process: register the tunnel's deployment, start BenchAgent_<trial>/run
  through the environment's ingress, wait for its output, then remove the deployment (and kill
  the run first if it did not finish, such as on the agent timeout).

The Restate Cloud key enters the sandbox only as a file that tunnel.mjs reads and deletes before
the agent starts. Model calls go to the leaderboard's in-sandbox meter with the run's dummy key,
as every harness's calls do; only the meter holds the inference token.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import tempfile
import uuid
from pathlib import Path
from typing import Any

import httpx
from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext, ModelUsage
from hlb import config

AGENT_DIR = Path(__file__).resolve().parent.parent / "agent"
REMOTE = "/opt/restate-harness-bench"
UPLOADS = ("package.json", "package-lock.json", "bridge.mjs", "tunnel.mjs", "install.sh", "start-cloud.sh")
MODEL_ID = "deepseek-ai/DeepSeek-V4.1-Flash:deepinfra"
REGION = "us"
# What Hugging Face's Sandbox API answers once a sandbox has died; the run is then over.
SANDBOX_DIED = ("The endpoint is paused", "Your endpoint is in error")
# The leaderboard's price for the model, in USD per million input, cached input and output tokens.
PRICE = config.board_price(MODEL_ID.split(":")[0])
# Deployments this process registered and has not removed yet: the runner's final clean-up removes
# only these, so concurrent runs on the same environment never touch each other's deployments.
REGISTERED: set[str] = set()


def cloud_urls() -> tuple[str, str]:
    """The Restate Cloud environment's admin and ingress base URLs."""
    host = f"{os.environ['RESTATE_ENV_ID'].removeprefix('env_')}.env.{REGION}.restate.cloud"
    return f"https://{host}:9070", f"https://{host}:8080"


def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ['RESTATE_AUTH_TOKEN']}"}


class RestateHarnessCloud(BaseAgent):
    @staticmethod
    def name() -> str:
        return "restate-harness"

    def version(self) -> str | None:
        """The Restate Harness version the agent's lockfile pins."""
        lock = json.loads((AGENT_DIR / "package-lock.json").read_text())
        return lock["packages"]["node_modules/@restatedev/harness"]["version"]

    async def setup(self, environment: BaseEnvironment) -> None:
        if not (AGENT_DIR / "dist" / "service.js").exists():
            raise RuntimeError(f"build the agent first: cd {AGENT_DIR} && npm ci && npm run build")
        await environment.exec(f"mkdir -p {REMOTE}", timeout_sec=60)
        for name in UPLOADS:
            await environment.upload_file(AGENT_DIR / name, f"{REMOTE}/{name}")
        await environment.upload_dir(AGENT_DIR / "dist", f"{REMOTE}/dist")
        result = await environment.exec(f"bash {REMOTE}/install.sh", timeout_sec=900)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "install.txt").write_text((result.stdout or "") + (result.stderr or ""))
        if result.return_code != 0:
            raise RuntimeError(f"Restate Harness install failed ({result.return_code}): {((result.stdout or '') + (result.stderr or ''))[-1500:]}")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        trial = str(getattr(self, "context_id", None) or getattr(self, "session_id", None) or uuid.uuid4())
        short = hashlib.sha256(trial.encode()).hexdigest()[:12]
        service, tunnel = f"BenchAgent_{short}", f"harness-{short}"
        token = secrets.token_urlsafe(24)
        admin, ingress = cloud_urls()
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        # No reply limit from the agent: the meter applies the model's longest reply (393,216 tokens).
        body = {
            "instruction": instruction,
            "model": MODEL_ID,
            "effort": "high",
            "contextWindow": 1048576,
            "baseUrl": "http://127.0.0.1:8787/v1",
            "bridgeUrl": "http://127.0.0.1:28790",
            "token": token,
            "trial": trial,
        }
        (self.logs_dir / "invocation-body.json").write_text(json.dumps({**body, "instruction": f"<{len(instruction)} characters>", "token": "<hidden>", "service": service}))
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / "key"
            key.write_text(os.environ["RESTATE_AUTH_TOKEN"])
            await environment.upload_file(key, f"{REMOTE}/.restate-key")
        await environment.exec(f"chmod 600 {REMOTE}/.restate-key", timeout_sec=60)
        started = await environment.exec(
            f"bash {REMOTE}/start-cloud.sh",
            env={"BRIDGE_TOKEN": token, "BENCH_GATEWAY_API_KEY": os.environ["HLB_SANDBOX_KEY"],
                 "BENCH_SERVICE_NAME": service, "RESTATE_TUNNEL_NAME": tunnel,
                 "RESTATE_ENVIRONMENT_ID": os.environ["RESTATE_ENV_ID"], "RESTATE_CLOUD_REGION": REGION,
                 "RESTATE_SIGNING_PUBLIC_KEY": os.environ["RESTATE_PUBLIC_KEY"]},
            timeout_sec=300,
        )
        out = (started.stdout or "") + (started.stderr or "")
        (self.logs_dir / "start.txt").write_text(out)
        if started.return_code != 0:
            raise RuntimeError(f"Restate Harness start failed ({started.return_code}): {out[-1500:]}")
        deployment_url = out.strip().splitlines()[-1].strip()

        deployment_id: str | None = None
        invocation_id: str | None = None
        summary: dict[str, Any] | None = None
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as http:
            try:
                r = await http.post(f"{admin}/deployments", json={"uri": deployment_url}, headers=auth())
                r.raise_for_status()
                registered = r.json()
                deployment_id = registered["id"]
                REGISTERED.add(deployment_id)
                names = [s.get("name") for s in registered.get("services", [])]
                if service not in names:
                    raise RuntimeError(f"deployment {deployment_id} registered {names}, not {service}")
                (self.logs_dir / "deployment.json").write_text(json.dumps({"id": deployment_id, "services": names}))
                r = await http.post(f"{ingress}/{service}/run/send", json=body,
                                    headers={**auth(), "idempotency-key": trial})
                r.raise_for_status()
                invocation_id = r.json()["invocationId"]
                (self.logs_dir / "invocation.txt").write_text(invocation_id + "\n")
                summary = await self._wait(http, ingress, invocation_id, environment)
                (self.logs_dir / "summary.json").write_text(json.dumps(summary))
            finally:
                await self._clean_up(http, admin, invocation_id if summary is None else None, deployment_id)
        self._fill(context, summary)

    async def _wait(self, http: httpx.AsyncClient, ingress: str, invocation_id: str, environment: BaseEnvironment) -> dict[str, Any]:
        """The run's output, polled every 5 s; Restate answers 470 while the run is not done.

        Every minute, a no-op command checks that the sandbox is still alive. Harbor streams other
        harnesses' commands from the sandbox, so a sandbox that dies ends their trial on the Sandbox
        API's error, which the leaderboard counts as an infrastructure failure. This makes a dead
        sandbox end this trial on the same error, instead of on the agent timeout that follows."""
        polls = 0
        while True:
            r = await http.get(f"{ingress}/restate/invocation/{invocation_id}/output", headers=auth())
            if r.status_code == 200:
                return r.json()
            if r.status_code != 470:
                raise RuntimeError(f"BenchAgent run {invocation_id} failed ({r.status_code}): {r.text[:2000]}")
            polls += 1
            if polls % 12 == 0:
                try:
                    await environment.exec("true", timeout_sec=60)
                except Exception as e:
                    if any(s in str(e) for s in SANDBOX_DIED):
                        raise
                    self.logger.warning("sandbox liveness check failed: %s", e)
            await asyncio.sleep(5)

    async def _clean_up(self, http: httpx.AsyncClient, admin: str, unfinished: str | None, deployment_id: str | None) -> None:
        """Kill a run that did not finish (its sandbox is going away) and remove the deployment."""
        async def go() -> None:
            if unfinished:
                r = await http.patch(f"{admin}/invocations/{unfinished}/kill", headers=auth())
                if r.status_code in (404, 405):
                    await http.delete(f"{admin}/invocations/{unfinished}?mode=kill", headers=auth())
            if deployment_id:
                r = await http.delete(f"{admin}/deployments/{deployment_id}?force=true", headers=auth())
                if r.status_code < 300 or r.status_code == 404:
                    REGISTERED.discard(deployment_id)
        try:
            await asyncio.shield(go())
        except Exception:  # noqa: BLE001 - the runner removes leftovers at the end
            self.logger.warning("Restate Cloud clean-up failed for %s", deployment_id, exc_info=True)

    def _fill(self, context: AgentContext, summary: dict[str, Any]) -> None:
        """Token counts and cost from the run's per-call usage. The reports use the meter's records."""
        calls: list[list[int]] = summary.get("calls", [])
        context.n_input_tokens = sum(c[0] for c in calls)
        context.n_output_tokens = sum(c[1] for c in calls)
        context.n_cache_tokens = sum(c[2] for c in calls)
        uncached = context.n_input_tokens - context.n_cache_tokens
        context.cost_usd = (uncached * PRICE["input"] + context.n_cache_tokens * PRICE["cached_input"]
                            + context.n_output_tokens * PRICE["output"]) / 1e6
        context.model_usage = {
            MODEL_ID: ModelUsage(n_input_tokens=context.n_input_tokens, n_cache_tokens=context.n_cache_tokens,
                                 n_output_tokens=context.n_output_tokens, cost_usd=context.cost_usd)
        }
        context.metadata = {"status": summary.get("status"), "reason": summary.get("reason"), "error": summary.get("error"),
                            "steps": summary.get("steps"), "model_calls": len(calls)}
