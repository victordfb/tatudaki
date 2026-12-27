---
description: Build a TatuDaki feature or issue with optional GitHub controls
agent: feature-orchestrator
---

Run the full TatuDaki feature workflow for: $ARGUMENTS

Optional flags after the issue or request: `--github` creates a branch and draft PR before work and commits, pushes and merges the PR after review passes; `--no-merge` stops after pushing and marking the PR ready; `--auto` with `--github` runs one issue end-to-end without waiting for plan approval (stops and reports on open questions or blockers). Use `/next` to loop through the whole roadmap automatically.
