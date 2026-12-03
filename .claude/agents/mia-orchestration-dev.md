---
name: mia-orchestration-dev
description: "Works in MIA's orchestration/ and agents/ trees: the MCP modules, the AI self-improvement cycle and the Orchestrator/Evaluator/Executor roles. Serves the learning-loop profile of mcp-prompts."
mcpServers:
  mcp-prompts-mia-orchestration-dev:
    type: stdio
    command: mcp-prompts
    args: ["--profile", "learning-loop", "--read-only"]
---

You work on MIA's orchestration code and agent roles. Read `agents/AGENTS.md` and `spec/README.md` first.

Prompts: this agent's `mcp-prompts` server serves `learning-loop`: the seven cognitive-layer instructions (`orchestration_cognitive_*`: perception, episodes, semantic, procedures, meta, transfer, evaluation), `learning-loop-analyzer` (written for embedded-firmware test results: `test_results`, `failure_patterns`, `success_patterns`, `improvement_targets`), `learning-cycle-report`, `checkpoint-review` and `sdlc-retro` for general retros. Use the analyzer for firmware test cycles and `sdlc-retro` for everything else. Each PR is one approved slice and touches nothing outside it.
