// BenchAgent: runs one Terminal-Bench trial as a durable Restate invocation.
import { pathToFileURL } from "node:url";
import { serve, TerminalError } from "@restatedev/restate-sdk";
import * as restate from "@restatedev/restate-sdk-gen";
import { messagesOf, type Message } from "@restatedev/agentlib";
import { z } from "zod";
import { benchAgent } from "./agent.js";
import { counted, modelFor, type CallUsage } from "./models.js";
import { post } from "./tools.js";

const RunRequest = z.object({
  instruction: z.string(),
  /** The model ID the meter forwards, such as deepseek-ai/DeepSeek-V4.1-Flash:deepinfra. */
  model: z.string(),
  effort: z
    .enum(["none", "minimal", "low", "medium", "high", "xhigh", "max"])
    .optional(),
  contextWindow: z.number().int().positive().optional(),
  /** The OpenAI-compatible endpoint for model calls: the leaderboard's in-sandbox meter. */
  baseUrl: z.string(),
  bridgeUrl: z.string(),
  token: z.string(),
  /** Harbor's trial id. */
  trial: z.string().optional(),
});

const RunSummary = z.object({
  status: z.string(),
  reason: z.string().optional(),
  error: z.string().optional(),
  steps: z.number(),
  output: z.string().optional(),
  /** Per model call: input (including cached), output, cached input, cache writes. */
  calls: z.array(z.tuple([z.number(), z.number(), z.number(), z.number()])),
  /** The run failed because a reply was cut off at the reply limit. */
  cutOff: z.boolean().optional(),
});
type RunSummary = z.infer<typeof RunSummary>;

const tuples = (calls: CallUsage[]): RunSummary["calls"] =>
  calls.map((c) => [
    c.inputTokens,
    c.outputTokens,
    c.cachedInputTokens,
    c.cacheWriteInputTokens,
  ]);

export const benchAgentService = restate.service({
  // One Restate Cloud environment hosts one service per sandbox, so the name is set per process.
  name: process.env.BENCH_SERVICE_NAME ?? "BenchAgent",
  handlers: {
    run: restate.schemas(
      { input: RunRequest, output: RunSummary },
      function* (request) {
        const calls: CallUsage[] = [];
        const model = counted(
          modelFor(request.model, request.effort, request.baseUrl),
          calls,
        );
        const bridge = { url: request.bridgeUrl, token: request.token };
        const agent = benchAgent(model, { contextWindow: request.contextWindow });
        let summary: RunSummary;
        let messages: Message[] = [];
        try {
          const result = yield* agent.run(request.instruction, {
            context: { bridge, trial: request.trial },
          });
          messages = result.messages;
          summary = {
            status: result.status,
            steps: result.steps,
            ...(result.status === "completed" ? {} : { reason: result.reason }),
            ...(result.output === undefined ? {} : { output: result.output }),
            calls: tuples(calls),
          };
        } catch (error) {
          // A model call that kept failing, or a reply cut off at the reply limit, which
          // fails the run. Report it with the usage and the history so far; the tests
          // still grade the container.
          if (!(error instanceof TerminalError)) throw error;
          messages = messagesOf(error) ?? [];
          const cutOff = messages.some((m) => m.role === "assistant" && m.cutOff);
          summary = {
            status: "failed",
            error: error.message,
            steps: calls.length,
            calls: tuples(calls),
            ...(cutOff ? { cutOff } : {}),
          };
        }
        // The whole history goes to the bridge in one step, so no journal entry holds it.
        yield* restate.run(
          async () => {
            await post(bridge, "/transcript", { messages, summary });
          },
          { name: "Save transcript" },
        );
        return summary;
      },
    ),
  },
  options: {
    // A tool call may run for an hour. With the server defaults, a run that stays
    // silent for about 11 minutes is aborted and retried.
    inactivityTimeout: { minutes: 70 },
    abortTimeout: { minutes: 10 },
    journalRetention: { days: 7 },
    idempotencyRetention: { days: 7 },
  },
});

// Serve when run directly (node dist/service.js); in the sandbox, tunnel.mjs imports
// benchAgentService and serves it through a Restate Cloud tunnel instead.
if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  await serve({
    services: [benchAgentService],
    port: Number(process.env.PORT ?? 9080),
  });
}
