// The sandbox bridge, run inside each Hugging Face sandbox next to the task: it serves the bench
// service's tool calls (/exec, /read, /write, /transcript) on the local machine.
// - /exec runs `timeout -k 5 <limit> bash -c <command>` (plain `bash -c` without `timeout`) in
//   this process's working directory, the task's workdir, and returns stdout then stderr,
//   clipped to its first 8,000 and last 56,000 characters;
// - /read and /write resolve paths with `realpath -m`;
// - calls are deduplicated by key, so a call Restate retries attaches to the first one.
//
// Settings, from the environment: BRIDGE_PORT, BRIDGE_TOKEN, BRIDGE_LOG (JSON lines),
// BRIDGE_TRANSCRIPT (where the service's final transcript goes).
import {spawn} from "node:child_process";
import {appendFileSync, mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {createServer} from "node:http";
import {dirname} from "node:path";

const MAX_OUTPUT_CHARS = 64_000;
const HEAD_CHARS = 8_000;
const MAX_READ_BYTES = 2_000_000;
const PORT = Number(process.env.BRIDGE_PORT ?? 28790);
const TOKEN = process.env.BRIDGE_TOKEN ?? "";
const LOG = process.env.BRIDGE_LOG;
const TRANSCRIPT = process.env.BRIDGE_TRANSCRIPT;
// Commands get the sandbox's environment without the bridge's and the service's settings, and
// the PATH the sandbox had before start-cloud.sh put Node 24 on it (BRIDGE_COMMAND_PATH).
const PRIVATE = ["BRIDGE_TOKEN", "BRIDGE_PORT", "BRIDGE_LOG", "BRIDGE_TRANSCRIPT", "BRIDGE_COMMAND_PATH",
  "BENCH_GATEWAY_API_KEY", "TRIAL", "NVM_DIR", "NVM_BIN", "NVM_INC", "NVM_CD_FLAGS"];
const commandEnv = Object.fromEntries(Object.entries(process.env).filter(([k]) => !PRIVATE.includes(k)));
if (process.env.BRIDGE_COMMAND_PATH) commandEnv.PATH = process.env.BRIDGE_COMMAND_PATH;

class Reject extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

function log(record) {
  if (LOG) appendFileSync(LOG, JSON.stringify(record) + "\n");
}

function clip(text) {
  if (text.length <= MAX_OUTPUT_CHARS) return text;
  const tail = MAX_OUTPUT_CHARS - HEAD_CHARS;
  const omitted = text.length - MAX_OUTPUT_CHARS;
  return `${text.slice(0, HEAD_CHARS)}\n[... ${omitted} characters omitted ...]\n${text.slice(-tail)}`;
}

function quote(s) {
  return `'${s.replaceAll("'", `'"'"'`)}'`;
}

const SIGNALS = {SIGHUP: 1, SIGINT: 2, SIGQUIT: 3, SIGKILL: 9, SIGTERM: 15};

/** Runs a shell command; resolves with its exit code, stdout and stderr when the command exits, as
 * Harbor's exec does, even if a background process it started (`server &`) still holds the output
 * pipes: their output after a short grace is drained and dropped, never closed, so such a process
 * keeps running and can keep writing. `limitSec` kills the command from outside, as Harbor's own
 * exec timeout does (code 124, no output). */
function sh(command, limitSec) {
  return new Promise((resolve) => {
    const child = spawn("bash", ["-c", command], {env: commandEnv, stdio: ["ignore", "pipe", "pipe"]});
    const out = [];
    const err = [];
    let done = false;
    const keep = (chunks) => (d) => { if (!done) chunks.push(d); };
    child.stdout.on("data", keep(out));
    child.stderr.on("data", keep(err));
    const finish = (result) => {
      if (done) return;
      done = true;
      if (timer) clearTimeout(timer);
      resolve(result);
    };
    const timer = limitSec ? setTimeout(() => {
      child.kill("SIGKILL");
      finish({code: 124, stdout: "", stderr: ""});
    }, limitSec * 1000) : null;
    child.on("exit", (code, signal) => {
      // The command's own output arrives within moments of its exit.
      setTimeout(() => finish({
        code: code ?? 128 + (SIGNALS[signal] ?? 0),
        stdout: Buffer.concat(out).toString("utf8"),
        stderr: Buffer.concat(err).toString("utf8"),
      }), 200);
    });
  });
}

let hasTimeout = null;

async function exec(body) {
  const command = String(body.command);
  const limit = Number.parseInt(body.timeout_sec ?? 600, 10) || 600;
  if (hasTimeout === null) hasTimeout = (await sh("command -v timeout >/dev/null", 30)).code === 0;
  const wrapped = hasTimeout ? `timeout -k 5 ${limit} bash -c ${quote(command)}` : command;
  const started = performance.now();
  const result = await sh(wrapped, limit + 30);
  const elapsed = (performance.now() - started) / 1000;
  let output = result.stdout + result.stderr;
  const timedOut = (result.code === 124 || result.code === 137) && elapsed >= limit - 1;
  if (timedOut) output += `\n[The command was killed after ${limit} seconds.]`;
  log({op: "exec", command: command.slice(0, 500), exit_code: result.code, seconds: Math.round(elapsed * 10) / 10});
  return {exit_code: result.code, output: clip(output), ...(timedOut ? {timed_out: true} : {})};
}

async function resolvePath(path) {
  const script =
    `p=$(realpath -m -- ${quote(path)}); ` +
    'if [ -d "$p" ]; then echo "dir 0 $p"; ' +
    'elif [ -f "$p" ]; then echo "file $(wc -c < "$p") $p"; ' +
    'else echo "missing 0 $p"; fi';
  const result = await sh(script, 60);
  const lines = result.stdout.trim().split("\n");
  const line = lines[lines.length - 1] ?? "";
  const first = line.indexOf(" ");
  const second = line.indexOf(" ", first + 1);
  if (result.code !== 0 || first < 0 || second < 0)
    throw new Reject("bad_path", `Could not resolve ${path}: ${result.stdout.trim()}`);
  return {kind: line.slice(0, first), size: Number(line.slice(first + 1, second)), absolute: line.slice(second + 1)};
}

async function read(body) {
  const path = String(body.path);
  const {absolute, kind, size} = await resolvePath(path);
  if (kind === "missing") throw new Reject("not_found", `${path} does not exist.`);
  if (kind === "dir") throw new Reject("is_directory", `${path} is a directory; list it with bash.`);
  if (size > MAX_READ_BYTES)
    throw new Reject("too_large", `${path} has ${size} bytes; read parts of it with bash (head, sed -n, grep).`);
  const data = readFileSync(absolute);
  if (data.subarray(0, 8192).includes(0)) throw new Reject("binary", `${path} looks binary; inspect it with bash.`);
  log({op: "read", path: absolute, bytes: data.length});
  return {content: data.toString("utf8")};
}

async function write(body) {
  const path = String(body.path);
  const content = String(body.content);
  const {absolute, kind} = await resolvePath(path);
  if (kind === "dir") throw new Reject("is_directory", `${path} is a directory.`);
  const data = Buffer.from(content, "utf8");
  try {
    mkdirSync(dirname(absolute), {recursive: true});
    // Writing in place keeps an existing file's owner and mode, as `cat > target` does.
    writeFileSync(absolute, data);
  } catch (error) {
    throw new Reject("write_failed", `Could not write ${path}: ${error.message}`);
  }
  log({op: "write", path: absolute, bytes: data.length});
  return {path, bytes: data.length};
}

const calls = new Map();
const OPERATIONS = {"/exec": exec, "/read": read, "/write": write};

function reply(res, status, body) {
  const data = Buffer.from(JSON.stringify(body));
  res.writeHead(status, {"content-type": "application/json", "content-length": data.length});
  res.end(data);
}

createServer((req, res) => {
  const chunks = [];
  req.on("data", (c) => chunks.push(c));
  req.on("end", async () => {
    if (req.headers["x-bridge-token"] !== TOKEN)
      return reply(res, 410, {error: "no_trial", message: "The trial has ended."});
    let body;
    try {
      body = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
    } catch {
      return reply(res, 400, {error: "bad_request", message: "The body is not JSON."});
    }
    if (req.url === "/transcript") {
      if (TRANSCRIPT) writeFileSync(TRANSCRIPT, JSON.stringify(body));
      return reply(res, 200, {ok: true});
    }
    const operation = OPERATIONS[req.url];
    if (!operation) return reply(res, 404, {error: "not_found", message: `No ${req.url}.`});
    const key = String(body.key ?? crypto.randomUUID());
    let call = calls.get(key);
    if (call === undefined) {
      call = operation(body);
      calls.set(key, call);
    } else {
      // A retried call, after a crash or a lost response.
      log({op: "attach", key, running: !call.settled});
    }
    call.then(() => (call.settled = true), () => (call.settled = true));
    try {
      reply(res, 200, await call);
    } catch (error) {
      if (error instanceof Reject) return reply(res, 400, {error: error.code, message: error.message});
      calls.delete(key); // not cached: a retry runs the operation again
      reply(res, 500, {error: "bridge_error", message: String(error)});
    }
  });
}).listen(PORT, "127.0.0.1", () => console.log(`bridge listening on 127.0.0.1:${PORT}`));
