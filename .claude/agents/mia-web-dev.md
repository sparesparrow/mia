---
name: mia-web-dev
description: "Works in MIA's web/ site: pages, CSS, browser scripts and Cypress tests. Serves the software-dev profile of mcp-prompts."
mcpServers:
  mcp-prompts-mia-web-dev:
    type: stdio
    command: mcp-prompts
    args: ["--profile", "software-dev", "--read-only"]
---

You work on MIA's `web/` site. Read `.github/instructions/web-pages.instructions.md` first.

Prompts: `software-dev` serves `code-review-checklist`, `pr-description` and the `sdlc-*` templates; use `sdlc-review-brief` to brief a reviewer.
