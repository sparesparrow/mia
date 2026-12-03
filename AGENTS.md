# AGENTS.md

Agent guidance for MIA that is not tied to one tool. Commands, architecture and conventions are in `CLAUDE.md`; the Orchestrator / Evaluator / Executor roles are in `agents/AGENTS.md`.

## Prompts and profiles

`.mcp.json` installs the `mcp-prompts` server with profiles `embedded-iot,agent-workflow`: the orchestrators for embedded IoT, multi-platform IoT and Android apps, the three analyst subagents, `mia-gpio-config`, the two claudepy workflows, `mia-pr-merge-gate`, `mia-subagent-pr-brief`, and the agent workflow (`sdlc-*`, `checkpoint-review`, `pr-description`, ...). The server is the global `@sparesparrow/mcp-prompts` package (>= 4.5.0, where the `sdlc` templates are in `software-dev`, `agent-workflow` and the retro also in `learning-loop`). `mcp-prompts profiles` lists the profiles; `mcp-prompts catalog --profile <a,b>` shows exactly what an install serves. Profiles are views: a profile only hides prompts, it never copies them.

A part of the repo that needs different prompts has a project subagent in `.claude/agents/` that starts its own server with that profile; the main session does not carry the extra tools.

| Area | Subagent | Profile it adds | Also read |
|---|---|---|---|
| `apps/rpi-backend`, `apps/esp32`, `apps/arduino` | `mia-backend-dev` | `mia-vehicle` (the seven `mia-car-*` templates, `mia-gpio-config`) | `.github/instructions/rpi-backend.instructions.md`, `runtime-protocols`, `cpp-platform` |
| `apps/android` | `mia-android-dev` | none: the session's `embedded-iot` already has the Android orchestrator and build-test cycle | `.github/instructions/android.instructions.md` |
| `orchestration/`, `agents/` | `mia-orchestration-dev` | `learning-loop` (cognitive layer, analyzer, retro) | `agents/AGENTS.md`, `spec/README.md` |
| `web/` | `mia-web-dev` | `software-dev` | `.github/instructions/web-pages.instructions.md` |

## Where prompts are used

| When | Prompt |
|---|---|
| Briefing a PR subagent | `mia-subagent-pr-brief` |
| Before any merge | `mia-pr-merge-gate`, then `sdlc-local-gate` |
| After every merged PR | `sdlc-retro` (at most three edits; edits to prompts go to `sparesparrow/mcp-prompts` as a PR) |
| Context nearly full, handoff, milestone | `checkpoint-review` |

The runtime must not depend on the prompt server (see `CLAUDE.md`); these prompts are for development agents only. The `mia-car` voice agent stays read-only and has no prompt server.
