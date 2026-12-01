// The bench service inside a Hugging Face sandbox, connected to Restate Cloud through an outbound
// tunnel instead of listening on a port. The Restate Cloud key arrives in the file named by
// RESTATE_KEY_FILE; this process reads it, deletes the file and keeps the key in memory only, so it
// is in no file or process environment the agent's commands can read. When the tunnel is up, the
// deployment URL to register goes to DEPLOYMENT_URL_FILE.
//
// Settings: RESTATE_KEY_FILE, RESTATE_ENVIRONMENT_ID, RESTATE_CLOUD_REGION,
// RESTATE_SIGNING_PUBLIC_KEY, RESTATE_TUNNEL_NAME, BENCH_SERVICE_NAME (read by the service
// definition) and DEPLOYMENT_URL_FILE.
import {readFileSync, unlinkSync, writeFileSync} from "node:fs";
import {connectTunnel} from "@restatedev/restate-sdk-tunnel";
import {benchAgentService} from "./dist/service.js";

const keyFile = process.env.RESTATE_KEY_FILE;
const authToken = readFileSync(keyFile, "utf8").trim();
unlinkSync(keyFile);
for (const name of ["RESTATE_KEY_FILE"]) delete process.env[name];

const connection = connectTunnel({
  region: process.env.RESTATE_CLOUD_REGION,
  environmentId: process.env.RESTATE_ENVIRONMENT_ID,
  authToken,
  signingPublicKey: process.env.RESTATE_SIGNING_PUBLIC_KEY,
  tunnelName: process.env.RESTATE_TUNNEL_NAME,
  services: [benchAgentService],
});
await connection.ready;
writeFileSync(process.env.DEPLOYMENT_URL_FILE, connection.deploymentUrl);
console.log(`tunnel ready for ${benchAgentService.name}: ${connection.deploymentUrl}`);
