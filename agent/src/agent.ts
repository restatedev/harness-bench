// The agent under test: a general coding agent built only from Restate Harness features, with
// its defaults for code mode (programmatic tool calling), tool search, tool-result
// previews and compaction.
import { agent, type Model } from "@restatedev/agentlib";
import { tools, type BenchContext } from "./tools.js";

// Generic on purpose: nothing about Terminal-Bench tasks.
const INSTRUCTIONS = `You are an autonomous coding agent working on a task inside a Linux \
container, through tools. Nobody will answer questions, so make reasonable assumptions and \
work until the task is done.

- Use bash to explore, install, build and run things. Use read_file, write_file and \
edit_file to work with files.
- Do what the task asks and nothing more: no features, refactoring or optimization beyond \
its requirements.
- Check your result with the most direct test available, such as a command, test or example \
the task gives, and fix what fails. Once the result meets the task's requirements, stop; \
don't keep testing extra cases, inputs or alternatives.
- Leave the container in the final state the task asks for, and stop background processes \
you started unless the task needs them running.
- Do not look up solutions to this task online.
- Be concise.

When the task is done, reply with a short summary of what you did, without calling tools.`;

export type Limits = {
  /** The model's context window. Restate Harness derives its compaction threshold from it: 90% of
   * what the window leaves after the reply. */
  contextWindow?: number;
};

export function benchAgent(model: Model, limits: Limits) {
  return agent<BenchContext>({
    model,
    name: "bench",
    instructions: INSTRUCTIONS,
    tools,
    ...(limits.contextWindow ? { contextWindow: limits.contextWindow } : {}),
    // Sized for runs of an hour; the defaults (10 steps, 128 tool calls) suit chat turns.
    maxSteps: 1000,
    maxToolCalls: 5000,
    // The tests grade the container, not the final answer.
    finalize: false,
  });
}
