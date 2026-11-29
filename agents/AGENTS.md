# Agent Registry

Three conversational AI agents — unhinged, sarcastic, and genuinely excellent at their jobs.

```mermaid
graph LR
    U[User] --> O["🎹 ORCHESTRATOR<br/>The Feral Maestro<br/>#e8a835"]
    O -->|"route to review"| E["🔌 EVALUATOR<br/>The Unhinged Analyst<br/>#5b8fb9"]
    O -->|"route to execute"| X["👁 EXECUTOR<br/>The Obsessive Closer<br/>#00e5ff"]
    E -->|"approved — execute"| X
    X -->|"done (already)"| U
```

## The Team

| Agent | Title | Color | Voice | Role |
|-------|-------|-------|-------|------|
| **ORCHESTRATOR** | The Feral Maestro | `#e8a835` gold | Brian / Charlie | Planning, coordination, creative brainstorming |
| **EVALUATOR** | The Unhinged Analyst | `#5b8fb9` blue | Daniel / George | Code review, analysis, invented metrics |
| **EXECUTOR** | The Obsessive Closer | `#00e5ff` cyan | Callum / Liam | Task execution, deployments, bug hunting |

## Roles and shapes

The three roles are fixed by function: the **orchestrator** plans and talks to the user, the **executor** does the work, the **evaluator** judges it. The personality that plays a role is a *shape*. This directory ships one shape, the one described above (Feral Maestro, Obsessive Closer, Unhinged Analyst); another set of personas can take over the same roles without touching the role names.

The avatar images are named after the roles, not the personas: `orchestrator.jpg`, `evaluator.jpg`, `executor.jpg` and `human.png` (the web page `web/agents/` serves identical copies from `web/assets/agents/`). The in-car voice personas Holly, Rimmer and Kryten are a separate, data-driven mechanism (`apps/rpi-backend/py-api/services/voice_fsm/personas/`, ADR-0015).

## Files

| File | Purpose |
|------|---------|
| `SOUL.md` | Shared personality DNA — universal rules, sarcasm calibration |
| `orchestrator.jpg`, `evaluator.jpg`, `executor.jpg`, `human.png` | Avatar images, named after the roles |
| `orchestrator/system-prompt.md` | Full system prompt for The Feral Maestro |
| `orchestrator/SKILL.md` | Capabilities, tools, personality markers |
| `orchestrator/elevenlabs-config.json` | ElevenLabs API payload (voice, widget, first message) |
| `evaluator/system-prompt.md` | Full system prompt for The Unhinged Analyst |
| `evaluator/SKILL.md` | Frameworks, tools, buffer overflow protocol |
| `evaluator/elevenlabs-config.json` | ElevenLabs API payload |
| `executor/system-prompt.md` | Full system prompt for The Obsessive Closer |
| `executor/SKILL.md` | Execution patterns, narration templates |
| `executor/elevenlabs-config.json` | ElevenLabs API payload |

## Deployment

```bash
# Deploy all three agents to ElevenLabs and write agent IDs to .env
python tools/scripts/deploy-agents.py

# Dry run (no API calls)
python tools/scripts/deploy-agents.py --dry-run

# Start the API server (signed URLs + webhook handler)
uvicorn services.agents_api:app --host 0.0.0.0 --port 8042

# Open the web UI
# http://localhost:8080/agents/
```

The `web/agents/` page is an internal tool: the publish workflow leaves it out, so it never reaches
<https://mia-suzmatra.vercel.app/>. The public site's voice guides are the three homepage agents Holly, Rimmer and
Kryten (`#posadka`), which live in the ElevenLabs workspace, not in this directory. The site map in
[web/README.md](../web/README.md) shows what is published and where.

## Platform Exports

| Platform | Format | Location |
|----------|--------|----------|
| **ElevenLabs** | API agent creation | agent IDs stored in `.env` |
| **Claude Code** | JSON agent entries | `.claude/agents.json` — keys: `el-orchestrator`, `el-evaluator`, `el-executor` |
| **OpenClaw** | Identity + Context markdown | `~/.openclaw/agents/{name}/` |

## Environment Variables Required

```bash
ELEVENLABS_API_KEY=              # Your ElevenLabs API key
ELEVENLABS_ORCHESTRATOR_AGENT_ID=  # Set by deploy-agents.py
ELEVENLABS_EVALUATOR_AGENT_ID=
ELEVENLABS_EXECUTOR_AGENT_ID=
ELEVENLABS_ORCHESTRATOR_VOICE_ID=  # Set manually after voice selection
ELEVENLABS_EVALUATOR_VOICE_ID=
ELEVENLABS_EXECUTOR_VOICE_ID=
AGENTS_API_PORT=8042
AGENTS_WEBHOOK_SECRET=           # From ElevenLabs dashboard
```
