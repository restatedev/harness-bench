#!/usr/bin/env bash
# Installs the Restate Harness runtime in a Hugging Face sandbox: Node.js 24 (through nvm, as Harbor
# installs Pi's Node) and the agent's pinned dependencies. Runs once per trial, in Harbor's agent
# setup phase, from /opt/restate-harness-bench.
set -euo pipefail
command -v curl >/dev/null 2>&1 || { (apt-get update -qq && apt-get install -y -qq curl ca-certificates) >/dev/null 2>&1 || apk add --no-cache curl bash >/dev/null 2>&1; }
export NVM_DIR="$HOME/.nvm"
if [ ! -s "$NVM_DIR/nvm.sh" ]; then
  curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.2/install.sh | env -u NODE_VERSION PROFILE=/dev/null bash >/dev/null
fi
. "$NVM_DIR/nvm.sh"
nvm install 24 >/dev/null
nvm use 24 >/dev/null
node --version
cd /opt/restate-harness-bench
npm ci --omit=dev --ignore-scripts --no-audit --no-fund --loglevel=error
