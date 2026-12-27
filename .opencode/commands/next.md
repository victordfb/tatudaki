---
description: Run the TatuDaki roadmap autonomously: next issue via /feature loop
agent: feature-orchestrator
---

Run the TatuDaki autonomous implementation loop until the roadmap is complete or a stop condition is hit.

Optional arguments: $ARGUMENTS (only `--no-merge` is honored: run one issue and stop after its PR is ready; any unknown flag stops the loop and is reported).

Loop:
1. Read the roadmap order in `docs/product.md` §7. Query GitHub (`victordfb/tatudaki`) with `gh` for milestones and issues. Consider only non-epic issues (exclude `type:epic`).
2. Summarize what is done concisely: current milestone closed/total counts, which issues are closed, and the latest closed issue.
3. Find the next issue: the first open non-epic issue in roadmap milestone order, then issue number ascending, skipping any issue with an open blocker (check the "Depends on:" line in its body and GitHub blocked-by dependencies). If the earliest milestone has no open issue, continue to the next milestone in roadmap order.
4. Show the next issue's roadmap id, number, title and the remaining issue count.
5. If there is no next issue, report that the roadmap is complete and stop.
6. Otherwise say "Starting /feature for <roadmap-id> (#<number>)" and run the full feature workflow from your instructions for that issue in AUTO MODE with GITHUB CONTROLS enabled (as if `--auto --github` were passed; forward `--no-merge` if present). Do not wait for confirmation: invoking this command is the explicit authorization.
7. If `--no-merge` was present, stop after the workflow reports the ready PR.
8. If the workflow stops for NEEDS_INPUT, BLOCKED, a plan-type issue, 3 failed rounds, CI or merge failure, dirty tree, non-main branch, missing label or any ambiguity: report the exact blocker and stop the loop. Never guess a business rule, bypass a gate or continue with an unmerged branch.
9. After a successful merge and issue close, fetch fresh GitHub state, update the status summary, and repeat from step 1 for the next issue.
