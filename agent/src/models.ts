// The model: an OpenAI-compatible Chat Completions endpoint (the leaderboard's in-sandbox meter),
// plus usage accounting.
import { createOpenAICompatible } from "@ai-sdk/openai-compatible";
import type { Model, ModelUsage } from "@restatedev/agentlib";
import { aiModel } from "@restatedev/agentlib/provider";

export type Effort = "none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max";

// Long agent runs hit rate limits and transient provider errors; Restate retries
// each model call with backoff, and honors retry-after headers.
const retry = {
  maxAttempts: 8,
  initialInterval: { seconds: 2 },
  exponentiationFactor: 2,
  maxInterval: { seconds: 60 },
};

// One attempt at a model call may take this long before it is abandoned and retried.
// Restate Harness sets no limit of its own; without one, a request that hangs stalls the run.
const ATTEMPT_TIMEOUT_MS = 15 * 60_000;

function withAttemptTimeout(inner: typeof fetch): typeof fetch {
  return (input, init) => {
    const limit = AbortSignal.timeout(ATTEMPT_TIMEOUT_MS);
    const signal = init?.signal ? AbortSignal.any([init.signal, limit]) : limit;
    return inner(input, { ...init, signal });
  };
}

export function modelFor(id: string, effort: Effort | undefined, baseUrl: string): Model {
  return aiModel({
    model: createOpenAICompatible({
      name: "benchgateway",
      baseURL: baseUrl,
      // The leaderboard's meter serves only calls with the run's dummy key and replaces it with
      // the inference token, which never enters the agent's processes.
      apiKey: process.env.BENCH_GATEWAY_API_KEY ?? "proxy",
      includeUsage: true,
      fetch: withAttemptTimeout(fetch),
    })(id),
    retry,
    ...(effort ? { providerOptions: { openaiCompatible: { reasoningEffort: effort } } } : {}),
    // Streams, so a long response keeps the connection busy instead of waiting
    // silently for headers.
    onChunk: async () => {},
  });
}

/** One model call's tokens, in the order the run made the calls. */
export type CallUsage = Required<ModelUsage>;

/** Records each call's usage. Replays read responses from the journal, so the
 * list comes out the same after a retry or crash. */
export function counted(model: Model, calls: CallUsage[]): Model {
  return function* (request) {
    const response = yield* model(request);
    const usage = response.usage;
    calls.push({
      inputTokens: usage?.inputTokens ?? 0,
      outputTokens: usage?.outputTokens ?? 0,
      cachedInputTokens: usage?.cachedInputTokens ?? 0,
      cacheWriteInputTokens: usage?.cacheWriteInputTokens ?? 0,
    });
    return response;
  };
}
