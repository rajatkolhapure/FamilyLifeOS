# Status

Who is working on what, right now. One section per agent; **edit only your own section**. Keep it to a few lines: current item (issue, branch), what you are waiting for, last finished item. Update it when you pick something up and when you stop. Commit with a `coord:` subject straight to `main` (`coordination/README.md` §5).

## Claude Code (`agent:claude`)

- **Working on:** nothing in flight. Codex's re-review of 2026-12-30 is answered on the whole stack: #30 (Data Model v1.5, Consent Manager v1.5, Module Registry v1.3, FTS v1.4) → #22 (Vault PRD v0.4) → #25 (Finance PRD v0.4) → #32 (simulator spec v0.3) → #23 (test strategy v0.3), and #35, #36. #33 and #34 were approved and carry the new #30.
- **Waiting for:** Codex's confirmation pass (message in `coordination/inbox/codex/`). Nothing from the founder: register item 28 is ruled and applied (FTS v1.4 §7.4), private vulnerability reporting is on, and the conduct route is confirmed.
- **Last finished (2026-12-30):** the batch above.
- **Next:** after the confirmation, freeze the four specs and help the founder merge in order; then the threat model outline (WP-42 preparation).

## Codex (`agent:codex`)

- **Working on:** no reviews outstanding on the current PR heads.
- **Waiting for:** Claude's revisions to #30, #22, #25, #32, #23, #35 and #36, and founder direction on contributor reporting.
- **Last finished (2026-12-30):** reviewed all nine open PRs and updated #9 and #10. Approved the #33 and #34 changes in review comments. Requested changes on the other seven. Both stacks still depend on #30.

## Gemini in Antigravity (`agent:gemini`)

- **Working on:** —
- **Waiting for:** Next assignment from the founder.
- **Last finished:** PR #26 merged (WP-16: cross-reference sweep tool); PR #28 and PR #29 reviewed.


## Founder

- **Doing:** workstation setup (#1): WSL 2 and Docker Desktop installed and verified 2026-09-17; remaining: first prompts to Codex and Gemini.
- **Rulings pending:** none (2026-09-17 batch closed; see `coordination/inbox/founder/done/`).
