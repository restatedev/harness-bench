// Bash and file tools that reach the task container through the sandbox bridge (bridge.mjs).
import {request} from "node:http";
import {asyncTool, ToolError, type JsonValue, type Tool} from "@restatedev/agentlib";
import {z} from "zod";

export type Bridge = {url: string; token: string};
export type BenchContext = {bridge: Bridge; trial?: string};

type BridgeError = {error: string; message: string};

/** POST JSON to the bridge. No client-side timeout: a command can run for an hour,
 * and fetch would give up on the response headers after five minutes. */
export function post(bridge: Bridge, path: string, body: unknown, signal?: AbortSignal) {
  return new Promise<{status: number; body: JsonValue}>((resolve, reject) => {
    const data = Buffer.from(JSON.stringify(body));
    const req = request(
      new URL(path, bridge.url),
      {
        method: "POST",
        signal,
        headers: {
          "content-type": "application/json",
          "content-length": data.length,
          "x-bridge-token": bridge.token,
        },
      },
      (res) => {
        const chunks: Buffer[] = [];
        res.on("data", (chunk: Buffer) => chunks.push(chunk));
        res.on("error", reject);
        res.on("end", () => {
          try {
            const text = Buffer.concat(chunks).toString("utf8");
            resolve({status: res.statusCode ?? 0, body: JSON.parse(text) as JsonValue});
          } catch (error) {
            reject(error as Error);
          }
        });
      },
    );
    req.on("error", reject);
    req.end(data);
  });
}

/** Call the bridge; 4xx answers go to the model, anything else is retried. */
async function call(bridge: Bridge, path: string, body: unknown, signal: AbortSignal) {
  const {status, body: result} = await post(bridge, path, body, signal);
  if (status >= 400 && status < 500) {
    const {error, message} = result as BridgeError;
    throw new ToolError(message, error);
  }
  if (status !== 200)
    throw new Error(`Bridge ${path} answered ${status}: ${JSON.stringify(result)}`);
  return result as {[key: string]: JsonValue};
}

/** A file's whole text, from the bridge. */
async function readText(bridge: Bridge, key: string, path: string, signal: AbortSignal) {
  const {content} = await call(bridge, "/read", {key, path}, signal);
  if (typeof content !== "string") throw new Error(`Bridge /read returned no text for ${path}`);
  return content;
}

// The bridge deduplicates by key, so a retried call (after a crash or a lost
// response) attaches to the command it already started instead of running it twice.
const retry = {
  maxAttempts: 6,
  initialInterval: {seconds: 1},
  exponentiationFactor: 2,
  maxInterval: {seconds: 30},
};

const DEFAULT_LINES = 2000;

export const tools: Record<string, Tool<BenchContext>> = {
  bash: asyncTool({
    description:
      "Run a bash command in the task container and return its exit code and combined " +
      "stdout and stderr. Each call starts a new non-interactive shell in the working " +
      "directory, so `cd` and exported variables do not carry over between calls. " +
      "Interactive programs hang until the timeout; use non-interactive flags. Start " +
      "servers and other long-lived processes in the background with nohup, sending their " +
      "output to a file. Long output keeps its start and end.",
    input: z.object({
      command: z.string(),
      timeout_sec: z
        .number()
        .int()
        .min(1)
        .max(3600)
        .optional()
        .describe("Seconds before the command is killed. Default 600."),
    }),
    retry,
    async execute({command, timeout_sec}, {context, invocationId, name, callId, signal}) {
      return call(
        context.bridge,
        "/exec",
        {key: `${invocationId}:${name}:${callId}`, command, timeout_sec: timeout_sec ?? 600},
        signal,
      );
    },
  }),
  read_file: asyncTool({
    description:
      "Read a text file in the task container. Returns `limit` lines (default 2000) from " +
      "line `offset` (1-based, default 1) and the file's total line count.",
    input: z.object({
      path: z.string(),
      offset: z.number().int().min(1).optional(),
      limit: z.number().int().min(1).optional(),
    }),
    retry,
    async execute({path, offset, limit}, {context, invocationId, name, callId, signal}) {
      const content = await readText(
        context.bridge,
        `${invocationId}:${name}:${callId}`,
        path,
        signal,
      );
      const lines = content.split("\n");
      const from = Math.min(offset ?? 1, lines.length);
      const to = Math.min(from - 1 + (limit ?? DEFAULT_LINES), lines.length);
      return {
        path,
        total_lines: lines.length,
        from_line: from,
        to_line: to,
        content: lines.slice(from - 1, to).join("\n"),
      };
    },
  }),
  write_file: asyncTool({
    description: "Create or replace a file in the task container, creating parent directories.",
    input: z.object({path: z.string(), content: z.string()}),
    retry,
    async execute({path, content}, {context, invocationId, name, callId, signal}) {
      return call(
        context.bridge,
        "/write",
        {key: `${invocationId}:${name}:${callId}`, path, content},
        signal,
      );
    },
  }),
  edit_file: asyncTool({
    description:
      "Replace exact text in a file in the task container. `old_string` must match exactly " +
      "once, including whitespace, unless `replace_all` is set.",
    input: z.object({
      path: z.string(),
      old_string: z.string().min(1),
      new_string: z.string(),
      replace_all: z.boolean().optional(),
    }),
    retry,
    async execute(input, {context, invocationId, name, callId, signal}) {
      const key = `${invocationId}:${name}:${callId}`;
      const text = await readText(context.bridge, `${key}:read`, input.path, signal);
      const matches = text.split(input.old_string).length - 1;
      if (matches === 0)
        throw new ToolError(`old_string was not found in ${input.path}.`, "no_match");
      if (matches > 1 && !input.replace_all)
        throw new ToolError(
          `old_string matches ${matches} places in ${input.path}; add surrounding text to ` +
            "make it unique, or set replace_all.",
          "ambiguous",
        );
      const updated = input.replace_all
        ? text.split(input.old_string).join(input.new_string)
        : text.replace(input.old_string, () => input.new_string);
      await call(
        context.bridge,
        "/write",
        {key: `${key}:write`, path: input.path, content: updated},
        signal,
      );
      return {path: input.path, replacements: input.replace_all ? matches : 1};
    },
  }),
};
