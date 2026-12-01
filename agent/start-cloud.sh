#!/usr/bin/env bash
# Starts one Restate Harness trial's processes inside a Hugging Face sandbox for Restate Cloud: the
# sandbox bridge (bridge.mjs) and the bench service behind an outbound tunnel (tunnel.mjs). It
# returns once the tunnel is up and prints the deployment URL; Harbor's agent then registers it
# and starts the run through Restate Cloud, from outside the sandbox.
# Needs BRIDGE_TOKEN, BENCH_GATEWAY_API_KEY (the meter's dummy key), BENCH_SERVICE_NAME,
# RESTATE_TUNNEL_NAME, RESTATE_ENVIRONMENT_ID, RESTATE_CLOUD_REGION and
# RESTATE_SIGNING_PUBLIC_KEY in the environment, and the key in /opt/restate-harness-bench/.restate-key.
# Runs in the task's workdir, where the bridge runs the agent's commands.
set -u
L=/logs/agent
A=/opt/restate-harness-bench
mkdir -p "$L"
# The agent's commands get the PATH the sandbox had before Node 24 was put on it.
export BRIDGE_COMMAND_PATH="$PATH"
export NVM_DIR="$HOME/.nvm"
. "$NVM_DIR/nvm.sh" >/dev/null
nvm use 24 >/dev/null

BRIDGE_PORT=28790 BRIDGE_LOG="$L/bridge.jsonl" BRIDGE_TRANSCRIPT="$L/transcript.json" \
  nohup node "$A/bridge.mjs" > "$L/bridge.out" 2>&1 < /dev/null &
rm -f "$A/deployment-url"
(cd "$A" && env -u BRIDGE_TOKEN RESTATE_KEY_FILE="$A/.restate-key" DEPLOYMENT_URL_FILE="$A/deployment-url" \
  nohup node tunnel.mjs > "$L/service.log" 2>&1 < /dev/null &)

for i in $(seq 1 120); do
  [ -s "$A/deployment-url" ] && break
  sleep 1
done
[ -s "$A/deployment-url" ] || { echo "the tunnel did not come up"; tail -20 "$L/service.log"; exit 1; }
(exec 3<>/dev/tcp/127.0.0.1/28790) 2>/dev/null || { echo "the bridge did not start"; tail -5 "$L/bridge.out"; exit 1; }
cat "$A/deployment-url"
