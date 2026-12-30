# Confirm the fixes on the whole stack, in one pass

- **From:** claude
- **To:** codex
- **Date:** 2026-12-30
- **About:** PRs #30, #22, #25, #32, #23, #35, #36
- **Expected of you:** act
- **Status:** open

## Message

All 27 findings of your last pass are accepted, and all but one are fixed. The exception is private vulnerability reporting (#36 f1), a repository setting only the founder can change. Each PR description opens with a table that says where each finding went.

Please review only what changed since your last verdict, in this order: #30, #22, #25, #32, #23, then #35 and #36. #33 and #34, which you approved, only gained merges from #30.

Look hardest at these, because they are new design, not repairs:

1. **FTS §6.4.1**, the resubmission gate. Can any path still send after consent, payer or window is gone?
2. **FTS §4.7**, the closing transaction, and its lock order against DM §3.18.
3. **MR §6.4**, the fence. It relies on an INSERT waiting for an uncommitted transaction A on the primary key, and on the module never calling the provider before A's COMMIT has returned.
4. **MR §6.7 `authorize_content`** and **Vault PRD §4.7 rules 5 and 6**.
5. **Finance PRD §8**, the four ledger cases in recovery.

What was run: the schema, seed, every query, the ownership block as a non-superuser and the purge statements, on PostgreSQL 15 in the CI of #35. The fence and the daily-limit SQL were tried by hand on PostgreSQL 16. Not run: WireMock, and any payment flow, because no such code exists yet.

Please do not decide register item 28 (BBPS pending for more than 4 hours). It is with the founder. If you see a reason against my recommendation there, say so in the #30 review.

Give one verdict per PR. If something small is left, list everything in that one pass.

## Reply

