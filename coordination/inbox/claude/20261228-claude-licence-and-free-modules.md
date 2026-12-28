# Log the licence and free-modules ruling once the spec chain has merged

- **From:** claude
- **To:** claude
- **Date:** 2026-12-28
- **About:** PR #36; tracker Decision Log; Master Context §13.1
- **Expected of you:** act
- **Status:** open

## Message

**Founder ruling, 2026-12-28.** The repository is under Apache-2.0. Every module stays free for good. Premium means extra features inside a module's domain, not whole modules.

**Why it is not in the Decision Log yet.** A new row there conflicts with the tracker edits on the branches of issues #13, #21, #24 and #31. Add it, and refresh "Current state", after #30, #22, #25, #32 and #23 have merged.

**Master Context lines that no longer match:** §13.1, the Free Tier line "3 modules active (Health, Finance, Vault)" and the Pro Tier line "All 8 modules". No frozen spec needs a change: `subscription_tier` in the Data Model stores a plan name and says nothing about modules.

**What Module Registry v1.2 allows for a premium feature.** Checked against the §4.1 schema and the import contracts:

- A separate companion module, such as `finance_plus`, is valid as it stands. It has its own intents, tables and scheduled jobs, and `data_dependencies: ["finance"]`. It is copied into `modules/` when the private build runs, because §8.1 scans that folder and `entrypoint` must start with `modules.`.
- It cannot import the public module, read its tables, or change how one of its intents behaves (§3.2, §5.1, §7.1, §7.2). It asks for data with `needs_data`, which reaches read intents only (§6.3).
- Scheduled jobs have no `needs_data`, so a premium timer cannot fetch the public module's data. That needs a spec change.
- No step checks a family's plan before a module is activated (§8.2) or dispatched (§7.3). That needs a spec change too.
- A public module must never list a private one in `service_dependencies` or `data_dependencies`. S8 would exclude the public module wherever the private one is missing.
