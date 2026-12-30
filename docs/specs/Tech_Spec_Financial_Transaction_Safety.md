# Tech Spec: Financial Transaction Safety

_Payment execution protocol, two-phase commit, the Healer, zombie recovery, refunds, FIN error taxonomy_

> **Status:** v1.10 — REVISION IN REVIEW (change-controlled edits to §4, §5, §6, §7 and §11.3 from Codex's re-reviews of v1.3 to v1.9; the five gates and the key rules are unchanged; re-freezes when Codex confirms them) · **Author:** Shantanu Chaudhary (Lead Product Architect) · **Last content change:** 2026-12-30
> **Canonical copy.** Converted to Markdown on 2026-09-16 from `Tech_Spec_Financial_Transaction_Safety_v1.1.docx` (original kept in `archive/originals/`). Content is unchanged; only formatting was converted. Superseded versions in the archive: `Tech_Spec_Financial_Transaction_Safety_v1.0.docx`.
> **Cited elsewhere as:** Tech_Spec_Financial_Transaction_Safety v1.1, Financial Safety spec, FTS §n.
> **Note:** Depends on: Data Model v1.9 (`resource_lock` §3.11, `supervisor_sessions` §3.7, audit write protocol §3.18) • Module Registry v1.6 (§6.2 last check, §6.4 ledger and fence, §6.7 hooks and ownership) • Tech_Spec_Supervisor_State_Machine v2.1 • NFR v2.2 • Consent Manager v1.5 (gate G5).

## 0. Document Governance

| Version | Date | Description of Change | Author |
|---|---|---|---|
| v1.0 | 2026-02-21 | Initial release. Payment execution protocol; two-phase commit; idempotency key lifecycle; Healer algorithm (5-min cron, AUDIT_LOG_WRITE priority); zombie classification decision tree; refund policy; concurrent payment prevention (resource_lock); FIN_001–FIN_015 error taxonomy; manual escalation protocol. | Shantanu Chaudhary |
| v1.1 | 2026-02-21 | Hardening patch (two independent reviewer rounds). Four changes: (1) §6.4 NOT_FOUND — explicit hard rule: Healer must reuse original idempotency_key, never generate new, with rationale. (2) §6.1 expanded — distributed lock promoted from Q&A to §6.1.1 (first-class algorithm); per-run processing cap added as §6.1.2; system-level circuit breaker added as §6.1.3. (3) §6.3 — AUDIT_LOG_WRITE exception block cross-references system circuit breaker at §6.1.3. (4) §11.3 — manual override now specifies SELECT FOR UPDATE on latest audit_log row + previous_hash recomputed inside same transaction to prevent hash chain corruption under concurrency. Reviewer 2: LAUNCH READINESS VERIFIED. | Shantanu Chaudhary |
| v1.2 | 2026-09-17 | Alignment release, no protocol change: (1) `session_status` renamed to `fsm_state` throughout to match Data Model v1.3 §3.7 (Inconsistency Register item 2); the columns `intent_type`, `bbps_transaction_ref_id`, `healer_poll_count` and `session_notes` this spec uses now exist there; (2) `resource_lock` is the table of Data Model v1.3 §3.11 — `DELETE FROM resource_lock` in the code blocks below is to be read as the release UPDATE (released_at, release_reason) defined there, and `resource_lock` is only ever released, never physically deleted (§9.2 note); (3) §1.3 wording fixed: every BBPS bill payment requires biometric approval regardless of amount (gate G4); the ₹100 figure comes from FSM §2's automation-tier examples (item 9); (4) action code BILL_PAYMENT_EXECUTED confirmed as canonical in Data Model v1.3 §6 (item 7); (5) audit rows are written through fn_lock_audit_tail / fn_append_audit (Data Model v1.3 §3.18), which is the §11.3 SELECT FOR UPDATE discipline made reusable. | Shantanu Chaudhary (with Claude Code) |
| v1.3 | 2026-09-21 | Codex review round 2 (issue #9 findings 1–4; issue #10 findings 2, 6, 11, 12; PR #25 finding 7; PR #20 finding 8). No gate, key rule or Healer decision changes; what changes is who does each write and through what. (1) New §4.6: the **kernel** owns Phase 1 and Phase 2 (session and payment audit rows); the module owns its business row and idempotency ledger and is brought level by `reconcile()`. (2) Every audit write in this document goes through `fn_lock_audit_tail` / `fn_append_audit` (Data Model v1.4 §3.18); the code blocks that show `INSERT INTO audit_log` or lock "the latest audit row" are read that way, and a recovered payment passes the provider's execution time as `occurred_at`. (3) §4.5 crash scenario B now agrees with §6.4: NOT_FOUND inside 24 hours is resubmitted with the original key, not failed. (4) §5.3 collision query uses `intent_type = 'PAY_BILL'` and `supervisor_sessions.resource_key`. (5) §6.3 never reuses a `previous_hash` stored in a task payload. (6) §6.4 calls the module's `reconcile()` before Phase 2, resubmits through an `execute` dispatch with `recovery`, and keeps working when the paying user's account has since been deleted. (7) §11.3: `fsm_exit_state` is mapped (`SUCCESS`), not copied from the session state. Lock release is an UPDATE everywhere (Data Model §3.11). | Shantanu Chaudhary (with Claude Code; review by Codex) |
| v1.4 | 2026-12-30 | Codex's targeted re-review of PR #30 (findings 1 and 3). (1) New §6.4.1, the resubmission gate: a queued resubmission is checked again at the moment it runs (session, payer, provider status, remaining provider window, consent for the exact purpose), and is closed without a send when any check says no. The original key and the original approval are kept. (2) New §4.7, the closing transaction: one procedure and one lock order for everything that takes a session out of EXECUTION; state is re-read after the locks, so a second completion writes nothing. (3) Elapsed time counts from `execution_started_at`, not from `updated_at`, which every Healer poll moves. (4) No provider call or module call happens while a database lock is held (§6.4). (5) The queue runs a `BILL_PAYMENT` task only when it is marked as a resubmission; the admin-review tasks of §4.4 use the same type and must never be sent. (6) §5.4 no longer aborts a session in EXECUTION. (7) Founder ruling of 2026-12-30 (register item 28): a payment that BBPS reports as PENDING is never moved to FAILED by elapsed time. After 4 hours the admin gets a critical alert; the session stays in EXECUTION and the biller stays locked until BBPS gives a definite answer or an admin overrides (§6.4, §7, §9.3, §11). `provider_seen_at` records that BBPS has known the payment, so a later NOT_FOUND cannot close or resend it. | Shantanu Chaudhary (with Claude Code; review by Codex) |
| v1.5 | 2026-12-30 | Codex's confirmation review of v1.4 (PR #30, five findings; the founder's pending-payment ruling is unchanged). (1) New §6.4.2, the recovery claim: one worker at a time may poll and decide about a session, and "this was never sent" is decided under the session lock before the module is told, so an old NOT_FOUND cannot override a newer PENDING. (2) Every positive BBPS answer is stored in the same transaction as the task it causes; a confirmation poll that contradicts it neither resends nor fails (§6.3, §7.4). (3) An acknowledged PENDING without a reference is told apart from a timeout (`provider_acknowledged`, §7.4). (4) The closing transaction locks all of the session's tasks in one order and updates only those (§4.7). (5) The admin override is a durable request that settles the module first and the kernel second, survives a restart, and releases the lock after COMMIT like every other close (§11.3). | Shantanu Chaudhary (with Claude Code; review by Codex) |
| v1.6 | 2026-12-30 | Codex's re-review of v1.5 (PR #30, four findings; no gate, key rule or founder ruling changes). (1) The **send interval**: a dispatch may write to BBPS only until `send_until`, which is stored on the session under its lock; nobody takes the session over, settles it or decides "never sent" before that interval has ended (§4.2, §6.4.1 step 6, §6.4.2, §11.3). (2) A task left in `processing` by a dead worker goes back to the queue when the next worker takes the session, and passes the whole gate again (§6.4.2). (3) The closing transaction reads every column its re-check uses, and a worker's close checks that the claim is still its own (§4.7). (4) The release of a claim is written out and clears both columns; the override takes its `task_id` from `RETURNING` (§6.4.2, §11.3). | Shantanu Chaudhary (with Claude Code; review by Codex) |
| v1.7 | 2026-12-30 | Codex's follow-up review of v1.6 (PR #30, two findings; the founder's pending-payment ruling and register item 32 are unchanged). (1) A positive status answer is stored by whoever received it, also after its claim is gone; only the current owner acts on it (§6.4.2). (2) v1.6 relied on a one-hour margin against a sender that is frozen after its last clock check, and no margin bounds a pause. New **send permit** (§6.4.3): at most one request may be outstanding per payment, and nothing is resent, declared unsent, failed or overridden until that sender has finished or its process is confirmed to have ended. Only SUCCESS from BBPS itself closes a payment earlier. | Shantanu Chaudhary (with Claude Code; review by Codex) |
| v1.8 | 2026-12-30 | Codex's follow-up review of v1.7 (PR #30, one finding). The 30-minute wait before "never sent" was counted from `send_until`, but a paused sender can send later than that. It now counts from `send_ended_at`, the latest moment at which a request can have left, stored when a permit ends; the NOT_FOUND must come from a poll **started** after the wait (§6.4.1, §6.4.2, §6.4.3). An admin's FAILED waits in the same way, and does not settle on evidence older than a possible send (§11.3). | Shantanu Chaudhary (with Claude Code; review by Codex) |
| v1.9 | 2026-12-30 | Codex's follow-up review of v1.8 (PR #30, one finding). The 30 minutes were assumed from the arrival at BBPS but counted from the end of the permit, so delivery time was missing. They are now one named end-to-end bound, `provider_visibility_bound`, from the latest possible send to the moment the status lookup shows the request (§6.4.3). The simulator guarantees it. For a real provider it is unset until it has been established, and while it is unset a NOT_FOUND never closes a payment, not even through an override (§6.4.1, §6.4.2, §11.3). | Shantanu Chaudhary (with Claude Code; review by Codex) |
| v1.10 | 2026-12-30 | Codex's follow-up review of the test strategy (PR #23, register item 34). One clock for every time a payment decision compares, `Clock.db_now()`, bound as a parameter: `$now` replaces `NOW()` in §2.3, §4.2, §5.3 and §11.3, and the override compares its own stored `decided_at`, no longer the task's `created_at` (§6.4.3, §11.3). The boundary test is worded so that it can be run. No rule or duration changes. | Shantanu Chaudhary (with Claude Code; review by Codex) |

> 📋 STATUS: HARDENED v1.1 — Architecture Frozen
> This document specifies the complete financial transaction safety protocol for FamilyLifeOS v1.
> It is the authoritative definition of: the Healer cron algorithm, the two-phase commit protocol,
> zombie state recovery, refund policy, and the FIN error taxonomy.
> v1.1 hardening: Healer distributed lock, per-run cap, system circuit breaker promoted to §6.1;
> NOT_FOUND key reuse hard rule added to §6.4; manual override hash chain concurrency fixed in §11.3.
> Two independent reviewers: Reviewer 2 verdict — LAUNCH READINESS VERIFIED.
> Change-control: any modification to §4 (Two-Phase Commit) or §6 (Healer) requires a new version
> number, written migration plan, and review before implementation.

## Table of Contents

- **1. Scope & Design Principles** — What this spec covers • What it explicitly does not cover • 5 core principles
- **2. The Payment Execution Protocol** — Step-by-step: Pay BESCOM Bill • Happy path • Pre-execution gates • Post-execution
- **3. Failure Classification Taxonomy** — Retryable vs Terminal • Decision tree • Failure modes by FSM state
- **4. Two-Phase Commit Protocol** — Phase 1: payment execution • Phase 2: audit log + session update • Crash scenarios
- **5. Idempotency Key Lifecycle** — Generation • Persistence timing • Collision detection • TTL • BBPS idempotency behaviour
- **6. The Healer: Background Reconciliation Algorithm** — §6.1.1 Distributed lock • §6.1.2 Per-run cap (starvation prevention) • §6.1.3 System circuit breaker • P1 AUDIT_LOG_WRITE • P2 Zombies • Backoff schedule
- **7. Zombie State Classification & Recovery Decision Tree** — Zombie definition • Classification by elapsed time • Auto-resolve vs escalate thresholds • §7.4 A payment that stays pending
- **8. Refund Policy & Auto-Initiation Rules** — When auto-refund • When admin review • Refund tracking • BBPS refund limitations
- **9. Concurrent Payment Prevention** — Resource lock protocol • Conflict response • Lock TTL • Deadlock prevention
- **10. Financial Error Code Taxonomy** — FIN_001–FIN_015 • Retryable flag • User-facing message • Healer action
- **11. Manual Escalation Protocol** — Admin dashboard view • Admin actions • Escalation triggers • Resolution checklist
- **12. Q&A** — Engineering • Finance/Legal • Operations

## 1. Scope & Design Principles

### 1.1 What This Spec Covers

This document specifies the safety envelope for all financial transactions executed by FamilyLifeOS in v1. The primary DPI rail is BBPS (Bharat Bill Payment System) for bill payments, with UPI as the underlying payment instrument. The reference flow throughout this document is the canonical 'Pay BESCOM electricity bill' scenario — the first vertical slice planned for production.
This spec defines:
- The exact sequence of operations from biometric approval to success confirmation
- The two-phase commit protocol that makes payment + audit log atomic
- The idempotency key lifecycle (generation, persistence timing, collision handling, TTL)
- The Healer cron algorithm in full — replacing the placeholder in FSM v2.1 §1.4
- Zombie transaction classification and recovery decision thresholds
- Refund policy: when the system auto-alerts admin vs when Healer auto-resolves
- Concurrent payment prevention using the resource_lock mechanism from the Data Model
- The FIN_001–FIN_015 error taxonomy with retry classification and user messages

### 1.2 What This Spec Does Not Cover

- Consent token lifecycle — covered in Tech_Spec_Consent_Manager.md (P0, Week 2)
- AA data fetch safety — covered in Tech_Spec_Consent_Manager.md
- ONDC commerce order safety — architecture mirrors this spec; details deferred to ONDC module
- UPI VPA (Virtual Payment Address) management — implementation detail, not safety concern
- Merchant onboarding or biller registration on BBPS — infrastructure, not runtime safety
- Anti-fraud / AML (Anti-Money Laundering) — deferred to Security_Threat_Model.md

### 1.3 Design Principles

> ✅ DESIGN PRINCIPLE: Idempotency is non-negotiable. Every external API call carries a UUID_v4 idempotency key persisted to the database before the call is made. Re-execution of the same key is always safe.

> ✅ DESIGN PRINCIPLE: The audit log is part of the transaction, not a side effect. A payment is not 'done' until both the BBPS response and the audit log write succeed. The two-phase commit protocol enforces this.

> ✅ DESIGN PRINCIPLE: Human sovereignty above Level 2. No autonomous financial execution. Every BBPS bill payment requires explicit biometric approval regardless of amount (gate G4, §2.2); the ₹100 figure in FSM §2 marks the Level 1/Level 2 automation boundary for other actions, not the biometric rule (v1.2 wording). The Healer may reconcile, but cannot approve new payments.

> ✅ DESIGN PRINCIPLE: Prefer explicit failure over silent success. If the system cannot confirm an outcome, it surfaces this to the Admin immediately rather than assuming success or silently discarding the transaction.

> ✅ DESIGN PRINCIPLE: Solo-founder operational reality. This spec must work without a 24/7 on-call engineer. The Healer handles the 2am crash. Admin escalation is the final safety net. All automated recovery must be idempotent, logged, and auditable.

## 2. The Payment Execution Protocol

### 2.1 Reference Flow: Pay BESCOM Electricity Bill

The canonical flow. All other BBPS bill payments follow the identical protocol with different biller_id values. The automation tier for this flow is Level 1 (Agent prepares, User approves via biometric).

### 2.2 Pre-Execution Gates (Must Pass in Order)

The system must pass all five gates before entering EXECUTION state. Failure at any gate aborts cleanly — no external API has been called, no money has moved.

| Gate | Check | Failure Action | FSM State |
|---|---|---|---|
| G1  RBAC | User role permits finance module access. Staff/Child/Passive roles rejected. | FIN_AUTH_001: 403 Forbidden. Alert Admin. | INTENT_ANALYSIS |
| G2  Resource Lock | Acquire UNIQUE lock on (family_id, 'BBPS_' + biller_id). Prevents concurrent payment to same biller. | FIN_009: 409 Conflict. Inform user a payment is already in progress. | REASONING |
| G3  Balance Fetch | Force-fetch bank balance via AA (bypasses TTL). Block if fetch fails or balance < bill amount + ₹50 buffer. | FIN_006 (stale) or FIN_005 (insufficient). Release lock. | REASONING |
| G4  Biometric Auth | Admin/Spouse provides fingerprint or Face ID. Required for all BBPS payments (all amounts, per Product decision). | FIN_008: Auth failed. Release lock. User may retry. | AWAITING_APPROVAL |
| G5  CONSENT_REVERIFY | v1.3: for the **exact purpose** `AA_BALANCE_FETCH` and the paying user as subject (Consent Manager v1.4 §5.2; Module Registry v1.2 §7.3 step 6), not "some AA handle". Re-check AA consent handle status in DB. Block if status != 'active'. Prevents TOCTOU race on consent revocation. | FIN_007: Consent expired. Route to consent renewal flow. Release lock. | CONSENT_REVERIFY |

### 2.3 The Happy Path (Step-by-Step)

After all 5 gates pass, the following sequence executes atomically where possible. Steps marked [DB] are database operations. Steps marked [EXT] are external API calls.

```sql
T+0   [DB]  Generate idempotency_key = UUID_v4()
      [DB]  UPDATE supervisor_sessions SET
                  fsm_state = 'EXECUTION',
                  idempotency_key = $key,
                  execution_started_at = $now,            -- v1.10: Clock.db_now(), §6.4.3
                  updated_at = NOW()
            WHERE session_id = $session_id
      -- POINT OF NO RETURN: session is now in EXECUTION.
      -- If server crashes after this line, Healer will reconcile.

T+1   [EXT] POST https://bbps.api/payment
            {
              'biller_id':        'BESCOM_KA_001',
              'amount_paise':     284700,          -- ₹2,847.00
              'upi_vpa':          'family@hdfcbank',
              'idempotency_key':  $key,
              'customer_params':  { 'account_no': '...' }
            }
      -- Timeout: 10 seconds. If no response → FIN_001 (Zombie recovery).

T+2a  [EXT SUCCESS] BBPS returns 200 + transaction_ref_id = 'BBPS-TXN-2847001'

T+2b  [DB]  BEGIN TRANSACTION  -- PHASE 2: atomic pair
      [DB]    INSERT INTO audit_log (
                family_id, user_id, action, details,
                previous_hash, current_hash, fsm_exit_state
              ) VALUES (
                $family_id, $user_id, 'BILL_PAYMENT_EXECUTED',
                '{"biller_id":"BESCOM_KA_001","amount_paise":284700,
                  "transaction_ref_id":"BBPS-TXN-2847001",
                  "idempotency_key":"$key","automation_tier":1}',
                $previous_hash, SHA256(...), 'SUCCESS'
              )
      [DB]    UPDATE supervisor_sessions SET
                  fsm_state = 'SUCCESS_CONFIRMATION',
                  updated_at = NOW()
              WHERE session_id = $session_id
      [DB]  COMMIT
      -- If COMMIT fails → AUDIT_LOG_WRITE queued (see §4.3). Session stays EXECUTION.

T+3   [DB]  DELETE FROM resource_lock
            WHERE family_id = $family_id AND resource_key = 'BBPS_BESCOM_KA_001'
      -- Release AFTER audit COMMIT. Never before.

T+4   [PUSH] Notify user: '✅ ₹2,847 paid to BESCOM. Ref: BBPS-TXN-2847001'
      [PUSH] Log WhatsApp/SMS confirmation if enabled in family preferences.
```

> 🔴 CRITICAL: Resource lock must be released AFTER Phase 2 COMMIT, never before. Releasing the lock before the audit log is written would allow a second concurrent payment attempt to start before the first is confirmed.

### 2.4 Sequence Diagram Summary

```text
User         App            FinanceAgent     BBPS API       Database
 |            |                  |               |              |
 |--'Pay'---->|                  |               |              |
 |            |--Intent--------->|               |              |
 |            |<-G1/G2/G3 check-|               |              |
 |            |--Show bill+amount|               |              |
 |<--Confirm--|                  |               |              |
 |--Biometric>|                  |               |              |
 |            |--G4/G5 pass----->|               |              |
 |            |                  |--Write key--->|              |
 |            |                  |               |<--[DB: key]--| T+0
 |            |                  |--POST payment>|              | T+1
 |            |                  |<--200+txn_ref-|              | T+2a
 |            |                  |               |--[Phase 2]-->| T+2b
 |            |                  |               |<--COMMIT-----|
 |            |                  |               |--[rel lock]->| T+3
 |<--✅ Push--|                  |               |              | T+4
```

## 3. Failure Classification Taxonomy

### 3.1 Two Axes of Classification

Every failure mode has two classification axes that determine the recovery path:
- Retryable vs Terminal: can we safely re-attempt the operation with the same idempotency key?
- Pre-execution vs Post-execution: did money leave the account before the failure?
Post-execution failures where money has moved are the most dangerous class. These require Healer reconciliation or Admin review — not silent discard.

### 3.2 Failure Mode Matrix

| Failure Mode | Phase | Retryable? | Money Moved? | Recovery Path | Error Code |
|---|---|---|---|---|---|
| BBPS timeout (>10s) | EXT call | Yes | Unknown | Healer: poll BBPS status | FIN_001 |
| BBPS 429 rate limit | EXT call | Yes (delayed) | No | Queue with backoff, notify user | FIN_002 |
| BBPS biller not found (404) | EXT call | No | No | FAILED state, notify user | FIN_003 |
| BBPS duplicate key ACK | EXT call | N/A | Already done | Return previous success result | FIN_004 |
| Insufficient balance | G3 gate | No (this session) | No | FAILED, notify user to top up | FIN_005 |
| AA fetch failed / stale balance | G3 gate | Yes | No | Retry AA fetch, block payment | FIN_006 |
| AA consent expired | G5 gate | After renew | No | Route to consent renewal flow | FIN_007 |
| Biometric auth failed | G4 gate | Yes (user retry) | No | Allow 3 attempts, then lock | FIN_008 |
| Resource lock conflict | G2 gate | After lock releases | No | 409 Conflict, inform user | FIN_009 |
| Audit log write failure (post-payment) | Phase 2 DB | Yes (Healer) | Yes | AUDIT_LOG_WRITE queued, Healer retries | FIN_010 |
| Zombie: session stuck in EXECUTION | Phase 2 | Via Healer poll | Unknown | Healer polls BBPS, classifies, resolves | FIN_011 |
| Debit confirmed, no BBPS success ACK | Phase 2 | No (admin review) | Yes | Admin alert, manual resolution | FIN_012 |
| Amount exceeds daily family limit | G1 gate | No | No | FAILED, notify Admin to review limit | FIN_013 |
| Session rehydration failed (Redis miss) | Server restart | Yes | No (pre-execution) | Rehydrate from PG journal, re-request biometric | FIN_014 |
| BBPS refund confirmed | Healer | N/A | Reversed | Log BILL_PAYMENT_REFUNDED, notify user | FIN_015 |

### 3.3 Failure Decision Tree

```text
FAILURE OCCURS
│
├── Was money debited? (check BBPS status or bank statement)
│   │
│   ├── NO → Is the error retryable?
│   │         ├── YES → Queue in offline_task_queue with exponential backoff
│   │         └── NO  → Mark session FAILED, release lock, notify user
│   │
│   └── YES (debit confirmed) →
│         ├── Is BBPS transaction_ref_id known?
│         │   ├── YES → Write audit log (Healer), mark SUCCESS_CONFIRMATION
│         │   └── NO  → FIN_012: Admin alert, manual review required
│         └── Did BBPS initiate refund?
│             ├── YES → Track refund_ref_id, poll for completion, log FIN_015
│             └── NO  → Admin alert + BBPS dispute escalation
│
└── Is the session a zombie? (EXECUTION state > 5 minutes)
    └── YES → Healer protocol (see §6)
```

## 4. Two-Phase Commit Protocol

### 4.1 Why Two Phases?

A financial system faces an inherent problem: the external API call (BBPS) and the database write (audit log) cannot be wrapped in a single atomic transaction — the database cannot hold a transaction open across an external HTTP call. The two-phase commit protocol is our solution: Phase 1 executes the payment; Phase 2 persists the evidence. The protocol guarantees that if Phase 2 fails, the Healer can always reconstruct Phase 2 from the idempotency key alone.

> ⚠ v1.3, how to read the code blocks in §4, §6 and §11.3. They were written before the audit write protocol existed. Wherever a block shows `INSERT INTO audit_log (...)`, `log_audit(...)`, a hash computed in SQL, or `SELECT ... FROM audit_log ... FOR UPDATE` to lock "the latest row", the implementation is the two-call protocol of Data Model v1.5 §3.18: `fn_lock_audit_tail(family_id)` → hash in application code → `fn_append_audit(...)`, inside the same transaction as the session update shown next to it. Wherever a block shows `DELETE FROM resource_lock`, the implementation is the release UPDATE of Data Model §3.11 / Q7 (`released_at`, `release_reason`). The order of operations and the transaction boundaries in the blocks are unchanged and binding. §4.6 says which component runs each block. v1.4: wherever a block takes a session out of EXECUTION, the implementation is the closing transaction of §4.7, whose lock order and re-checks override the block.

### 4.2 Phase 1: Payment Execution

```sql
-- Phase 1 is a DB transaction to set the 'point of no return' state

BEGIN TRANSACTION;
  -- Persist idempotency key BEFORE any external call (NFR v2.1 mandate)
  UPDATE supervisor_sessions
    SET fsm_state  = 'EXECUTION',
        idempotency_key = $idempotency_key,   -- UUID_v4, generated in INTENT_ANALYSIS
        execution_started_at = $now,          -- v1.10: Clock.db_now(), §6.4.3. v1.4: written here once, never again (§6.4 counts from it)
        send_until      = $now + INTERVAL '30 seconds',  -- v1.6: the send interval (§6.4.2). RETURNING it:
                                              -- the execute dispatch carries exactly this value as deadline_at
        send_permit     = $permit,            -- v1.7: fresh UUID, the permission to send once (§6.4.3)
        sender_instance = $instance_id,       -- v1.7: the process that holds it
        updated_at      = NOW()
    WHERE session_id = $session_id
      AND fsm_state = 'CONSENT_REVERIFY'  -- guard: only advance from correct state
      AND family_id = $family_id;              -- row-level security

  -- Verify exactly one row was updated (race condition guard)
  -- If 0 rows: session was already advanced by another process → abort
COMMIT;

-- Only after DB COMMIT: execute external API call
bbps_response = POST_TO_BBPS(payload, idempotency_key=$idempotency_key)

-- Do NOT catch all exceptions here. Let Phase 2 handle based on response.
```

### 4.3 Phase 2: Audit Log + Session Update (Atomic Pair)

```sql
-- Phase 2: DB transaction that atomically writes audit log AND updates session
-- CRITICAL: Both writes happen in one transaction. If the DB crashes mid-Phase-2,
-- the COMMIT fails, the session stays in EXECUTION, and Healer reconciles.

IF bbps_response.status == 'SUCCESS':

  BEGIN TRANSACTION;
    INSERT INTO audit_log (
      log_id, family_id, user_id, action, details,
      previous_hash, current_hash, fsm_exit_state, timestamp
    ) VALUES (
      gen_random_uuid(), $family_id, $user_id,
      'BILL_PAYMENT_EXECUTED',
      -- canonical JSON (sorted keys, no spaces) — see Data Model §3.6
      '{"biller_id":"BESCOM_KA_001","amount_paise":284700,
        "transaction_ref_id":"BBPS-TXN-2847001",
        "idempotency_key":"$key","automation_tier":1,
        "bbps_ack_received_at":"2026-02-21T10:30:00Z"}',
      $previous_hash,
      SHA256(log_id || user_id || action || canonical_details || previous_hash),
      'SUCCESS',
      NOW()
    );

    UPDATE supervisor_sessions
      SET fsm_state = 'SUCCESS_CONFIRMATION',
          updated_at = NOW()
      WHERE session_id = $session_id;
  COMMIT;

  -- ONLY after COMMIT: release resource lock, notify user
  DELETE FROM resource_lock WHERE family_id=$family_id AND resource_key=$lock_key;
  push_notification(user_id=$user_id, message='✅ ₹2,847 paid to BESCOM')

ELIF bbps_response.status == 'FAILED':
  -- See §4.4 for BBPS FAILED path

ELIF exception (timeout, crash, network error):
  -- Session stays in EXECUTION. Healer picks up after 5 minutes.
  -- Do NOT release resource lock. Healer will release after reconciliation.
  -- Do NOT notify user. Healer will notify after resolution.
```

### 4.4 BBPS FAILED Response Path

```sql
IF bbps_response.status == 'FAILED':

  BEGIN TRANSACTION;
    -- Log the failure for audit trail
    INSERT INTO audit_log (..., action='BILL_PAYMENT_FAILED',
      details='{"reason":"BBPS_REJECTED","bbps_error_code":"' + code + '"}',
      fsm_exit_state='FAILED');

    UPDATE supervisor_sessions
      SET fsm_state = 'FAILED', updated_at = NOW()
      WHERE session_id = $session_id;

    -- Was money debited despite FAILED status? (some BBPS edge cases)
    -- If bbps_response.debit_confirmed == True: queue for admin review
    INSERT INTO offline_task_queue (task_type='BILL_PAYMENT', payload='{
      "reason":"BBPS_FAILED_AFTER_DEBIT",
      "idempotency_key":"$key",
      "biller_id":"BESCOM_KA_001",
      "amount_paise":284700
    }') WHERE $debit_confirmed == True;
  COMMIT;

  DELETE FROM resource_lock WHERE family_id=$family_id AND resource_key=$lock_key;
  push_notification(user_id=$user_id, message='❌ Payment failed. No money was deducted.')
  -- If debit_confirmed: message='⚠ Payment rejected. Your bank may have debited — we are investigating.'
```

### 4.5 Crash Scenarios & Guaranteed Recovery

| Crash Moment | System State After Restart | Recovery Action | User Impact |
|---|---|---|---|
| Server crashes before Phase 1 COMMIT | Session in previous state (AWAITING_APPROVAL). Idempotency key NOT written. | Session rehydrated from PG journal. User re-prompted for biometric. New idempotency key generated. | Minor: re-approve. No money moved. |
| Server crashes after Phase 1 COMMIT, before BBPS call | Session in EXECUTION. No BBPS call made. v1.7: its send permit is outstanding until the start wrapper confirms that the old process has ended (§6.4.3). | Healer detects zombie after 5 min. BBPS status poll returns NOT_FOUND. v1.3: inside the provider window the Healer **resubmits with the original idempotency key** through the gate of §6.4.1 (§6.4 hard rule; this row said "set to FAILED" since v1.0 and contradicted it). Exactly one payment request reaches BBPS, carrying the persisted key. Past the window: FAILED, lock released. | Minor: ~5 min delay. The bill the user approved is paid once. |
| Server crashes after BBPS SUCCESS, before Phase 2 COMMIT | Session in EXECUTION. Money moved. Audit log NOT written. | Healer detects zombie. BBPS poll confirms SUCCESS. Healer writes audit log (AUDIT_LOG_WRITE task). Session → SUCCESS_CONFIRMATION. | Minimal: user not immediately notified. Healer notifies within 5 min. |
| Phase 2 DB crash mid-transaction (COMMIT fails) | Session in EXECUTION. Audit log partially written (rolled back). | Identical to above — Healer reconciles from BBPS poll + idempotency key. | Minimal: same as above. |
| Server crashes after Phase 2 COMMIT, before lock release | Session SUCCESS_CONFIRMATION. Lock still held in resource_lock. | Healer detects stale lock (held > 30 min, session SUCCESS). Releases lock. | None: user was already notified via push before crash. |

### 4.6 Who runs which step (v1.3)

Module Registry v1.1 had the module write the payment's audit row beside its own state change and return before the session moved. This document requires audit row and session update in **one** transaction (§4.3). Both cannot hold: a crash between the module's commit and the session update left a paid, audited payment in EXECUTION, and the Healer audited it a second time. v1.3 settles it (Module Registry v1.3 §6.7 is the module-side contract):

| Step | Runs in | Writes |
|---|---|---|
| Gates G1–G5 (§2.2) | Kernel (Supervisor). G3's forced balance fetch is done by the Finance module in a `prepare` dispatch, through the DPI Gateway | `resource_lock` row (G2) |
| Phase 1 (§4.2) | Kernel, one transaction | session → `EXECUTION` with the key; audit `BILL_PAYMENT_INITIATED` |
| The BBPS call | Finance module, in the `execute` dispatch, through the DPI Gateway | its own transaction A before the call (ledger `pending`, business row `INITIATED`) and transaction B after it (business outcome, ledger `final`) |
| Phase 2 (§4.3, §4.4) | Kernel, one transaction, on receiving the module's response | audit `BILL_PAYMENT_EXECUTED` or `BILL_PAYMENT_FAILED` **and** the session update; then the lock release |
| Recovery (§6) | Kernel (Healer) | calls `reconcile()` on the module so its business row and ledger reach the same outcome, **then** runs Phase 2 |

The module never writes `supervisor_sessions`, `resource_lock` or a `BILL_PAYMENT_*` audit row. The kernel never writes the module's tables. Transaction B and Phase 2 are separate transactions under separate database roles; the pair is safe because B comes first, the session leaves EXECUTION only in Phase 2, and every step after Phase 1 is idempotent, so any crash in between is a zombie that the Healer closes. The four crash scenarios of §4.5 are unchanged by this; scenario C ("after BBPS SUCCESS, before Phase 2 COMMIT") now has two sub-cases, before and after transaction B, and `reconcile()` being a no-op in the second is what the crash test asserts.

An `execute` dispatch that ends without a valid response (module exception, invalid envelope, deadline passed) is **outcome unknown**, not failure: the session stays in EXECUTION and the lock stays held (Module Registry v1.3 §6.5, §9 rule 3).

### 4.7 The closing transaction (v1.4)

Four callers can take a payment session out of EXECUTION: the kernel's normal Phase 2, the Healer's AUDIT_LOG_WRITE recovery (§6.3), the Healer's zombie sweep (§6.4), and the admin override (§11.3). Two of them can arrive together: a slow Phase 2 and a Healer run, or a Healer run and an admin. v1.3 locked the audit chain first and never looked at the session again, so the one that waited wrote a second audit row for the same payment. All four now use one procedure (steps 2, 3 and 6 revised in v1.5, steps 1, 3 and 6 in v1.6 and v1.7):

```text
close_payment(family_id, session_id, idempotency_key, action, exit_state, new_fsm_state, details, occurred_at,
              claim?, never_sent?)      -- claim: a worker's recovery claim, the override's task_id; none for normal Phase 2

BEFORE the transaction, no lock held:
  provider status, if the caller needs one; then module.reconcile(...) (Module Registry §6.7)

BEGIN   -- READ COMMITTED
  1. SELECT fsm_state, idempotency_key, user_id, provider_seen_at, no_send_decided_at, recovery_claim, send_permit   -- v1.6, v1.7
       FROM supervisor_sessions WHERE session_id = $1 AND family_id = $fid FOR UPDATE
  2. SELECT task_id FROM offline_task_queue                          -- v1.5: the whole set, not only the caller's task
       WHERE family_id = $fid AND payload->>'session_id' = $1
         AND task_type IN ('AUDIT_LOG_WRITE', 'BILL_PAYMENT', 'ADMIN_OVERRIDE') AND status IN ('pending','processing')
       ORDER BY task_id FOR UPDATE                                    -> locked_tasks
  3. RE-CHECK, using only what steps 1 and 2 returned:
       fsm_state = 'EXECUTION' AND idempotency_key = the caller's key?
         NO  -> somebody has already closed it. Set the task to 'succeeded' if it is still open.
                COMMIT. Append nothing, notify nobody. Return ALREADY_CLOSED.
       the caller passed a claim? then: recovery_claim = claim                                              (v1.6)
         NO  -> ROLLBACK. Return CLAIM_LOST. Close nothing, release nothing: the new holder decides.
       send_permit IS NULL, or BBPS itself reports SUCCESS for this key, or the caller is that permit's own dispatch? (v1.7)
         NO  -> ROLLBACK. Return SENDER_UNCONFIRMED. A request may still leave (§6.4.3): the lock stays held.
       closing as "never sent" (§6.4.1)? then also: no_send_decided_at IS NOT NULL AND provider_seen_at IS NULL
         NO  -> ROLLBACK. The session stays in EXECUTION, the lock stays held; critical alert (FIN_012).  (v1.5)
  4. SELECT lock_id FROM resource_lock WHERE session_id = $1 AND released_at IS NULL FOR UPDATE
  5. fn_lock_audit_tail -> hash in application code -> fn_append_audit(action, details, exit_state, occurred_at)
  6. UPDATE supervisor_sessions SET fsm_state = new_fsm_state, recovery_claim = NULL, recovery_claimed_at = NULL        -- the permit is NOT cleared here (§6.4.3)
       WHERE session_id = $1 AND family_id = $fid
     UPDATE offline_task_queue SET status = 'succeeded' WHERE task_id = ANY(locked_tasks)              -- v1.5
COMMIT
AFTER the COMMIT, and only after it: release the lock (UPDATE resource_lock, Data Model §3.11), then notify.
```

- **Lock order is binding:** session row, the session's task rows by `task_id`, resource lock, audit chain head. This is Data Model §3.18's rule, "business rows first, the chain head last", with the names filled in. One order for every caller means no deadlock.
- **The task set cannot grow while it is locked (v1.5).** Whoever inserts a task that carries a `session_id` locks the session row first. An admin-review item (§4.4) carries no `session_id` and is never closed here.
- **Exactly one audit row per outcome.** Step 3 decides it, not the caller's earlier read. A test that counts rows is the proof: for each pair of callers, both start, one is held between steps 1 and 5, both finish, and the chain holds one closing row. v1.5 adds: a normal Phase 2 (no task) against a P1 task and a P3 task of the same session, all at once: no deadlock, both tasks end, one closing row.
- **Re-check tests (v1.6).** A late acknowledgement sets `provider_seen_at` between the no-send decision and step 1: no closing row, the lock stays held, FIN_012. A worker whose claim was replaced between `reconcile` and step 1: CLAIM_LOST, no closing row, the lock stays held.
- If the caller finds the session closed with a **different** outcome (the Healer reads SUCCESS, an admin has set FAILED), it still writes nothing and raises the FIN_012 admin alert.
- Exit pairs for payments: `BILL_PAYMENT_EXECUTED` goes with `SUCCESS`; `BILL_PAYMENT_FAILED`, `BILL_PAYMENT_ZOMBIE_FAILED` and `BILL_PAYMENT_HEALER_FAILED_CONFIRMATION` go with `FAILED`; `BILL_PAYMENT_INITIATED` carries NULL; `ADMIN_SESSION_OVERRIDE` carries the mapped new status.
- `details` of `BILL_PAYMENT_EXECUTED` include `executed_at`, the provider's execution time, as well as the `occurred_at` argument, because the hash covers only `details` (Data Model v1.5 §3.6).
- A crash after COMMIT and before the lock release is the last row of §4.5: the stale-lock sweep releases it.

## 5. Idempotency Key Lifecycle

### 5.1 Generation

One idempotency key is generated per supervisor_session at the start of the INTENT_ANALYSIS state — before any external API is called. Format: UUID_v4 (RFC 4122). No other format is acceptable. The key is generated in the application layer (Python uuid.uuid4()), never by the database.

```python
# Python — generated once per session, at INTENT_ANALYSIS entry
import uuid
idempotency_key = str(uuid.uuid4())
# Example: '550e8400-e29b-41d4-a716-446655440000'

# Persisted to supervisor_sessions.idempotency_key before any external call
# (NFR v2.1 §3 mandate: 'must be persisted to DB before external API call')
```

### 5.2 Persistence Timing (Critical)

The idempotency key MUST be written to supervisor_sessions as part of the Phase 1 COMMIT, which occurs before the BBPS API call. If the key is generated but not yet persisted, and the server crashes, the key is lost — and on restart, a new key will be generated. This is safe only before Phase 1. After Phase 1, the key must be durable.

> ⚠ WARNING: Never pass an idempotency_key to an external API before persisting it to the database. The BBPS API may process the payment successfully while the crash prevents the key from being saved, leaving no way to identify the duplicate on retry.

### 5.3 Collision Detection

```sql
-- Before generating a new key, check for any recent key for the same intent
-- This prevents two identical payments if user double-taps within a session

SELECT idempotency_key, fsm_state
FROM supervisor_sessions
WHERE family_id = $family_id
  AND intent_type = 'PAY_BILL'                         -- v1.3: the intent code; 'BILL_PAYMENT' was never stored
  AND resource_key = 'BBPS_' || $biller_id             -- v1.3: a column (Data Model v1.4 §3.7), same format as the lock
  AND fsm_state NOT IN ('FAILED', 'ABORTED', 'SUCCESS_CONFIRMATION')
  AND created_at > $now - INTERVAL '24 hours';         -- v1.10: the kernel writes a session's created_at from the same clock
-- Served by idx_session_intent_lookup (family_id, intent_type, resource_key, created_at DESC).
-- v1.2 read intent_payload->>'biller_id', but the payload nests it under "entities", so the check
-- never matched and a double tap minted a second session and key.

-- If a row is found: return that session's status to the user.
-- Do NOT create a new session. Do NOT generate a new idempotency key.
```

### 5.4 TTL and Cleanup

- Idempotency keys are valid for 72 hours from creation (covers the 48h offline_task_queue expiry + buffer)
- After 72 hours: the supervisor_session record is archived (fsm_state = 'ABORTED' if not already terminal). v1.4: never a session in EXECUTION, which only §4.7 may close
- The Healer's 48h failed_permanent cutoff for offline_task_queue is the effective operational boundary
- BBPS itself guarantees idempotency for 24 hours per key — our 72h window exceeds this, but Healer retries must always query BBPS status before re-submitting after 24h

### 5.5 BBPS Idempotency Behaviour

BBPS guarantees that submitting the same idempotency_key twice within 24 hours returns the original transaction result without re-executing. This means:
- FIN_004 (duplicate key ACK) is a success path, not an error. Extract transaction_ref_id from the duplicate ACK response and proceed with Phase 2 normally.
- After 24 hours: BBPS will treat a re-submitted key as a new transaction. The Healer must therefore query BBPS status endpoint by transaction_ref_id, not re-submit by idempotency_key, if >24h have elapsed. v1.4: the Healer stops one hour earlier, 23 hours after `execution_started_at` (§6.4.1).

## 6. The Healer: Background Reconciliation Algorithm

### 6.1 Overview

The Healer is a cron job that runs every 5 minutes (changed from 15-minute placeholder in FSM v2.1 §1.4 — tracker item resolved). It is the sole automated recovery mechanism for stuck transactions. It runs with SYSTEM_ACTOR_UUID identity and all its actions are written to the audit log.
The Healer operates a strict priority queue. AUDIT_LOG_WRITE tasks are always processed first — they represent confirmed payments without a paper trail, which is the highest-risk state. Bill payment zombies are processed second. All other queue types follow.

#### 6.1.1 Distributed Lock (Non-Overlapping Cron)

The Healer must acquire a global distributed lock before processing any tasks. This prevents two Healer instances from running simultaneously — which could occur during deployment restarts, cron mis-fires, or horizontal scaling.

```python
# At the START of every Healer run — before any task processing
healer_lock = redis.SET(
  key   = 'healer:global_lock',
  value = healer_instance_id,   # unique per cron invocation
  NX    = True,                 # only set if key does not exist (SETNX semantics)
  EX    = 600                   # TTL = 10 minutes (2x max expected run duration)
)

IF healer_lock is None:
  # Lock already held by another instance — skip this run entirely
  log.info('Healer skipped: lock held by another instance')
  exit(0)

# Lock acquired — proceed with task processing
# Lock is released at end of run, or expires automatically after 10 min
# Auto-expiry ensures a crashed Healer does not block the next run indefinitely
try:
  run_healer_priority_queue()
finally:
  redis.DELETE('healer:global_lock')  # explicit release if run completes normally
```

#### 6.1.2 Per-Run Processing Cap (Starvation Prevention)

Each Healer run processes a maximum number of tasks per priority tier. This prevents a large backlog of P1 tasks from consuming the entire run duration, starving zombie detection (P2) — which has real-time recovery implications.

| Priority | Max Tasks Per Run | Rationale |
|---|---|---|
| P1 — AUDIT_LOG_WRITE | 20 tasks | Each task involves 1 BBPS poll + 1 DB transaction. 20 × ~3s = 60s max. AUDIT_LOG_WRITE tasks retry every run so uncapped would block P2. |
| P2 — Zombie Sessions | 30 tasks | Each zombie involves 1 BBPS poll. 30 × ~2s = 60s max. Zombies are time-sensitive (blocking resource locks). |
| P3 — BILL_PAYMENT retries | 50 tasks | Re-submissions are fast (no BBPS poll, just queue). 50 tasks × ~0.5s = 25s max. |
| P4/P5 — LOW priority | 100 tasks combined | Data and notification tasks. Fast. No financial risk if deferred. |

Tasks not processed in the current run remain in 'pending' status and are picked up in the next run (5 minutes later). The cap is a safety valve, not a rate limit — most runs will process far fewer tasks than the cap.

#### 6.1.3 System-Level Circuit Breaker

Individual task failures are handled per-task (retry with backoff). But if the Healer's DB or BBPS connectivity is systemically broken, per-task escalation is insufficient — the Healer will spend the entire run retrying tasks that cannot succeed. The system circuit breaker detects this pattern and escalates at the Healer level.

```python
# System circuit breaker — evaluated once per Healer run, after processing

# Count consecutive BBPS call failures in this run
IF bbps_consecutive_failures >= 5:
  alert_admin(CRITICAL: 'Healer: BBPS unreachable in 5+ consecutive calls. Halting BBPS tasks.')
  # Skip remaining BBPS-dependent tasks for this run
  # Next run will retry — BBPS may have recovered

# Count consecutive DB write failures in this run
IF db_write_consecutive_failures >= 3:
  alert_admin(CRITICAL: 'Healer: DB writes failing. All financial tasks halted.')
  # This is existential — DB failure means audit log cannot be written.
  # Do NOT continue processing. Alert is urgent.
  exit(1)  # non-zero exit triggers PagerDuty / uptime monitor alert

# Count total Healer run failures across runs (persisted in Redis)
healer_global_failure_count = redis.INCR('healer:run_failures') IF this_run_had_any_failure
IF healer_global_failure_count >= 3:
  alert_admin(CRITICAL: 'Healer has failed in 3+ consecutive runs. Manual inspection required.')
  # Reset counter after alert so the next success resets the pattern
  redis.SET('healer:run_failures', 0) IF this_run_succeeded_fully
```

> ℹ INFO: The Healer may not make new payment decisions. It can only reconcile, log, notify, and escalate. It cannot approve a payment, generate a new idempotency key for a fresh transaction, or modify the approved_amount of a session.

### 6.2 Healer Priority Queue

| Priority | Task Type | Condition | Rationale |
|---|---|---|---|
| P1 — CRITICAL | AUDIT_LOG_WRITE | Payment succeeded (BBPS confirmed), audit log INSERT failed. Session in EXECUTION. | Money moved. No paper trail. Highest legal and trust risk. |
| P1 — CRITICAL | ADMIN_OVERRIDE (v1.5) | An admin's decision is stored but not finished (§11.3) | A person has decided. Finish it on both sides, exactly once. Not before the send interval has ended (§6.4.2, v1.6). |
| P2 — HIGH | Zombie Sessions | supervisor_sessions WHERE fsm_state='EXECUTION' AND execution_started_at < NOW() - 5min | Money may have moved. Outcome unknown. Blocking resource lock. |
| P3 — MEDIUM | BILL_PAYMENT resubmissions | offline_task_queue WHERE task_type='BILL_PAYMENT' AND status='pending' AND next_retry_at <= NOW() AND payload->>'resubmit' = 'true'. A task left in 'processing' comes back to 'pending' through §6.4.2 (v1.6) | The provider said NOT_FOUND when the task was queued. That may no longer be true, so each task passes the resubmission gate (§6.4.1) when it runs. A `BILL_PAYMENT` task without `resubmit` is an admin-review item (§4.4); the Healer never executes it. |
| P4 — LOW | CONSENT_REFRESH | offline_task_queue WHERE task_type='CONSENT_REFRESH' | Data staleness. No financial risk. |
| P5 — LOW | NOTIFICATION | offline_task_queue WHERE task_type='NOTIFICATION' | User experience. No financial risk. |

### 6.3 P1: AUDIT_LOG_WRITE Recovery Algorithm

```sql
# Healer processes AUDIT_LOG_WRITE tasks FIRST, before all other work.

SELECT * FROM offline_task_queue
WHERE task_type = 'AUDIT_LOG_WRITE'
  AND status = 'pending'
  AND next_retry_at <= NOW()
ORDER BY created_at ASC;  -- oldest first: FIFO for audit chain integrity

FOR each task:
  payload = parse_json(task.payload)
  # payload contains: {
  #   'session_id', 'family_id', 'user_id',
  #   'action', 'details', 'amount_paise',
  #   'transaction_ref_id', 'idempotency_key', 'executed_at'
  # }
  # v1.3: NO previous_hash in the payload. A hash captured when the task was queued is stale by the
  # time it runs. The chain head is read under the lock, inside the transaction below
  # (fn_lock_audit_tail), and the hash is computed then. 'executed_at' is the provider's execution
  # time and is passed as p_occurred_at, so the row says when the money moved and chain_seq says
  # when we recorded it (Data Model v1.4 §3.6).

  # v1.4: steps 1 and 2b run with no database lock held. Step 3 is the closing transaction of §4.7: it locks
  # session, then task, then the resource lock, then the chain head; re-reads the state; and if the session has
  # left EXECUTION it marks the task 'succeeded' and appends nothing. The hash of step 2 is computed inside it.

  # 1. Verify the BBPS transaction is still confirmed (paranoia check). v1.5: under the recovery claim (§6.4.2)
  bbps_status = GET_BBPS_STATUS(idempotency_key=payload.idempotency_key, transaction_ref_id=payload.transaction_ref_id)

  IF bbps_status == 'SUCCESS':
    # 2. Recompute hash using canonical payload
    current_hash = SHA256(log_id || user_id || action || canonical_details || previous_hash)

    # 2b (v1.3). Bring the module level first: finance.reconcile(idempotency_key, outcome='executed',
    #     external_ref, occurred_at). Idempotent; a no-op if the module had already finalised.
    # 3. Write audit log + update session in one atomic transaction
    BEGIN TRANSACTION;
      INSERT INTO audit_log (... all fields ...) VALUES (...)
      UPDATE supervisor_sessions SET fsm_state='SUCCESS_CONFIRMATION' WHERE session_id=$id
      UPDATE offline_task_queue SET status='succeeded' WHERE task_id=$task_id
    COMMIT;

    # 4. Release resource lock (may still be held)
    DELETE FROM resource_lock WHERE resource_key = payload.resource_key

    # 5. Notify user (may not have been notified yet)
    push_notification('✅ ₹' + amount + ' paid. Ref: ' + transaction_ref_id)

  ELIF bbps_status == 'FAILED':
    # BBPS subsequently failed — mark as FAILED. This is unusual but possible.
    # v1.4: reconcile(outcome='failed'), then close_payment (§4.7); the lines below are its content.
    log_audit(action='BILL_PAYMENT_HEALER_FAILED_CONFIRMATION', ...)
    UPDATE supervisor_sessions SET fsm_state='FAILED'
    UPDATE offline_task_queue SET status='succeeded'  # task resolved, outcome is FAILED
    push_notification('⚠ Payment outcome unclear. Admin has been notified.')
    alert_admin(FIN_012)

  ELIF bbps_status IN ('NOT_FOUND', 'PENDING'):
    # v1.5: a contradiction. BBPS had said SUCCESS when this task was queued, and provider_seen_at records it.
    # Never resend, never mark FAILED, never drop the task. The session stays in EXECUTION, the lock stays held.
    increment_retry(task, backoff_schedule)
    alert_admin(CRITICAL: FIN_012, 'BBPS confirmed this payment and now reports ' + bbps_status)

  ELIF exception:
    # DB or BBPS unreachable — back off and retry
    increment_retry(task, backoff_schedule)
    IF task.retry_count >= task.max_retries:
      UPDATE offline_task_queue SET status='failed_permanent'
      # TASK-LEVEL: individual task exhausted retries
      alert_admin(CRITICAL: 'Audit log unresolvable for session ' + session_id)
    # SYSTEM-LEVEL: if DB write_consecutive_failures >= 3, system circuit breaker fires
    # (see §6.1.3 — system circuit breaker halts all further processing this run)
```

### 6.4 P2: Zombie Session Recovery Algorithm

```sql
# Find all sessions stuck in EXECUTION for more than 5 minutes
SELECT s.*, r.resource_key
FROM supervisor_sessions s
LEFT JOIN resource_lock r ON r.session_id = s.session_id
WHERE s.fsm_state = 'EXECUTION'
  AND s.execution_started_at < NOW() - INTERVAL '5 minutes'   -- v1.4: was updated_at, which each poll moves
  AND s.family_id != SYSTEM_FAMILY_UUID  -- exclude system sessions
ORDER BY s.updated_at;   -- v1.4: least recently polled first, so long-pending payments cannot use up the cap of §6.1.2
# v1.4: no FOR UPDATE. v1.3 held these row locks across the provider calls below, for every zombie at once.
# This is only a list of candidates. Two Healer instances are kept apart by the Redis lock (§6.1.1) and, if that
# fails, by the closing transaction (§4.7), which locks one session at a time and re-reads its state.

FOR each zombie_session:
  elapsed = NOW() - zombie_session.execution_started_at   # v1.4: fixed at Phase 1, so 30 min / 4 h / 23 h are reached

  # Step 0 (v1.5): take the recovery claim (§6.4.2). Not obtained -> next session. Everything written below is
  # written under the session row lock and only while the claim is still this worker's.

  # Step 1: Query BBPS for authoritative status
  bbps_status = GET_BBPS_STATUS(
    idempotency_key   = zombie_session.idempotency_key,
    transaction_ref_id = zombie_session.bbps_transaction_ref_id  # may be null
  )

  # Step 2: Classify and act (see §7 decision tree)
  MATCH bbps_status:

    CASE 'SUCCESS':
      # Money moved, outcome known — write audit log
      # v1.4: in a short transaction: session FOR UPDATE, still EXECUTION?, no open AUDIT_LOG_WRITE task for it?
      # v1.5: the same transaction sets provider_seen_at (if NULL) and bbps_transaction_ref_id. The answer and the
      # task it causes are stored together or not at all, so a restart cannot forget that BBPS confirmed the payment.
      queue_task(AUDIT_LOG_WRITE, priority=P1, payload={session details})
      # Task will be processed in next Healer run (P1 priority)

    CASE 'FAILED':
      # Money did not move (or was reversed by BBPS)
      # v1.5: first store the answer (provider_seen_at), as for SUCCESS.
      # v1.7: with a send permit outstanding, stop here and look again next run (§6.4.3).
      # v1.3: finance.reconcile(idempotency_key, outcome='failed') first, then the closing transaction (§4.7):
      log_audit(action='BILL_PAYMENT_ZOMBIE_FAILED', actor=SYSTEM_ACTOR_UUID)
      UPDATE supervisor_sessions SET fsm_state='FAILED'
      DELETE FROM resource_lock WHERE resource_key = zombie_session.resource_key
      push_notification('❌ Payment could not be completed. Please try again.')

    CASE 'PENDING':
      # v1.4: BBPS knows this payment. Written once, together with the reference if BBPS gave one (§7.4).
      UPDATE supervisor_sessions SET provider_seen_at = COALESCE(provider_seen_at, NOW())
      # BBPS still processing — classify by elapsed time
      IF elapsed < 30_min:
        # Normal BBPS processing delay — wait and re-check next run
        pass  # Healer will pick up again in 5 minutes
      ELIF 30_min <= elapsed < 4_hours:
        # Extended delay — alert Admin, keep waiting
        alert_admin(FIN_011, 'BBPS payment pending for ' + elapsed)
      ELIF elapsed >= 4_hours:
        # v1.4, founder ruling 2026-12-30: unknown is not failed. v1.3 set FAILED here, which freed the biller
        # while BBPS could still complete the payment, so the same bill could be paid twice.
        # The session stays in EXECUTION, the lock stays held, and polling continues.
        alert_admin(CRITICAL: FIN_011, 'Payment still pending at BBPS. Please check it.')
        push_notification('Your payment is still being processed. Please do not pay this bill again.')
      # Alerts and the user message go out once per level; the critical alert repeats every 24 h (§7.4).

    CASE 'NOT_FOUND' AND zombie_session.provider_seen_at IS NOT NULL:
      # v1.4: BBPS has reported this payment before, so "not found" is a contradiction (for example an expired
      # record), not proof that nothing was paid. No resubmission, no close. Admin decides (§7.4).
      alert_admin(CRITICAL: FIN_011, 'BBPS no longer reports a payment it had accepted. Please check it.')

    CASE 'NOT_FOUND':
      # Key not found on BBPS — payment was never submitted (or BBPS status API is lagging).
      #
      # ⚠ HARD RULE: The Healer MUST reuse the original idempotency_key when re-queuing.
      # It must NEVER generate a new key. Generating a new key would turn a safe re-submission
      # into a fresh payment — bypassing biometric approval and potentially double-charging.
      # If BBPS later processes the 'lost' original request AND the re-submission,
      # the shared idempotency_key guarantees BBPS dedups them. A new key has no such safety.
      #
      IF elapsed < 23_hours:   # v1.4: 24 h minus a safety margin of 1 h, see §6.4.1
        # Within BBPS idempotency window — may be re-submitted with original key, IF the gate agrees.
        # v1.4: queueing decides nothing. §6.4.1 checks everything again when the task runs. At most one open
        # resubmission task per session (checked under the session row lock).
        # BBPS will dedup if the original request was received but status API was lagging.
        # v1.3: the task is executed as an `execute` dispatch to the Finance module with the SAME
        # key and recovery={mode:'resubmit', reason:'provider_not_found'} (Module Registry v1.2 §6.2,
        # §6.4). That flag is what lets the module call BBPS for a ledger row that is 'pending'.
        # v1.6: if a resubmission task of this session is already open, no second one is queued; a task that a dead
        # worker left in 'processing' has been put back to 'pending' by the claim (§6.4.2).
        # No gate is re-run and no approval is asked again: the user approved this exact payment,
        # and the key makes it the same payment. The Healer never creates or approves one.
        queue_task(BILL_PAYMENT, priority=P3, payload={
          resubmit=True,
          idempotency_key=zombie_session.idempotency_key,  # MUST be original key
          session_id=zombie_session.session_id,
          biller_id=..., amount_paise=...
        })
      ELSE:
        # At or near the end of the 24h BBPS idempotency window — re-submission is unsafe.
        # v1.4: close as not executed, §6.4.1 "Closing without a send".
        # BBPS will treat the original key as a NEW transaction (double payment risk).
        # Mark FAILED; user must retry fresh (which generates a new key with fresh biometric).
        UPDATE supervisor_sessions SET fsm_state='FAILED'
        push_notification('Payment expired. Please retry from the app.')

    CASE exception (BBPS unreachable):
      # Cannot determine status — increment zombie counter, alert if persistent
      IF zombie_session.healer_poll_count >= 3:
        alert_admin(FIN_011, 'BBPS unreachable for 15+ minutes. Manual check required.')
```

> ℹ v1.3, deleted users. The zombie sweep does not filter on the paying user's `deleted_at`. If the user asked for account deletion while their payment was in EXECUTION, the session is still there (Data Model v1.4 §4.3; Consent Manager v1.4 §2.2) and the Healer finishes it exactly as above, writing as SYSTEM_ACTOR_UUID. A status poll needs no consent of the user. A NOT_FOUND for a deleted user is **not** resubmitted: the person has left, so the session goes to FAILED with `session_notes = 'user deleted before submission'` (v1.4: through §6.4.1, so this also holds when the deletion arrives after the task was queued). The nightly purge skips a user who still has a session in EXECUTION.

#### 6.4.1 The resubmission gate (v1.4)

A resubmission sends real money some minutes or hours after the user approved it. Between the moment the Healer queues it and the moment it runs, the payer may have withdrawn consent or deleted the account, the original request may have surfaced at BBPS, or the 24-hour window may have closed. A task queued at 23 h 59 min and run at 24 h 04 min would be a **new** payment under an old key. So nothing known at queue time is trusted. When a P3 task runs, in this order:

```text
RESUBMIT(task)                                             not_after = execution_started_at + 23 h
  0. Recovery claim (§6.4.2, v1.5):                                        not obtained -> next run
  1. Session (plain read): fsm_state = 'EXECUTION' and the same key?       NO -> task 'succeeded', stop
                           provider_seen_at IS NULL?                       NO -> task 'cancelled', no send, no close (§7.4)
  2. Provider status for the key:   NOT_FOUND            -> continue
                                    SUCCESS / FAILED / PENDING -> task 'cancelled'; act on the answer as in §6.4
                                    unreachable or KEY_REF_MISMATCH -> no send; session stays in EXECUTION; next run
  3. Window: now < not_after?                                              NO -> close without a send
  4. Payer is a live member of the family?                                 NO -> close without a send
  5. CONSENT_REVERIFY (Consent Manager §5.2) for the exact purpose and subject of the original dispatch
     (AA_BALANCE_FETCH, the payer):   PASS -> stamp a NEW reverified_at
                                      FAIL -> close without a send
                                      provider unreachable -> no send; session stays in EXECUTION; next run
  6. Short transaction: session FOR UPDATE, task FOR UPDATE; the claim is still ours (v1.5); repeat 1, 3, 4 and the database reads of 5;
     send_permit IS NULL (v1.7, §6.4.3) and no_send_decided_at IS NULL?   NO -> no send; session stays in EXECUTION; next run
     send_until := the earlier of now + 30 s and not_after (v1.6, §6.4.2); a new send_permit for this instance (v1.7); task -> 'processing'; COMMIT
  7. Dispatch phase=execute with the ORIGINAL key, recovery = {mode: 'resubmit', reason: 'provider_not_found',
     not_after}, the new reverified_at, and deadline_at = the send_until stored in step 6, never a fresh one (v1.6)
```

- **Nothing is approved again.** Biometric approval (G4) covers this payment, this amount and this key, and it stands. Step 5 is a check that the consent still exists, not a new request. G3 is not repeated either: the balance was checked for this approval, and BBPS refuses a payment that the account cannot cover.
- **The last guard is at the door.** The DPI Gateway refuses a BBPS payment when `deadline_at` or `not_after` has passed, or when `reverified_at` is older than 60 seconds (Module Registry §6.2), and it checks immediately before it writes to the socket. A process that stalls between step 6 and the send until `deadline_at` therefore sends nothing. `deadline_at` is the stored end of the send interval, so whoever reads the session knows how long a send is still possible (v1.6). A withdrawal in those last seconds is the case Consent Manager §8.3 already accepts for a first send: the payment was approved and checked, and is under way.
- **Why 23 hours, and why from `execution_started_at`.** BBPS counts 24 hours from the first request it received, which cannot be earlier than the Phase 1 COMMIT. Counting from Phase 1 is therefore on the safe side. The hour in hand covers clock differences and a slow run. It is our margin, not a BBPS figure.

**Closing without a send.** NOT_FOUND can also mean that the status API lags behind (§6.4). So a refusal never closes a young session:

| When a check says no | The Healer does |
|---|---|
| `elapsed` < 30 min, or the visibility bound (§6.4.3; 30 min in Phase 1) has not passed since the latest possible send, or is unset (v1.9; v1.8: the later of `send_until` and `send_ended_at`, §6.4.3; the status API can lag behind a resubmission too) | Sends nothing, leaves the session in EXECUTION, looks again next run |
| Otherwise, when no send permit is outstanding (v1.7, §6.4.3), and the poll of step 2 was started after that wait (v1.8): step 2 of **this** run said NOT_FOUND, and `provider_seen_at` is NULL | v1.5: first the no-send decision of §6.4.2; if it is refused, nothing else in this row happens. Then `reconcile(outcome='not_executed')`, which makes the key unusable in the module ledger, also when no ledger row existed (Module Registry §6.4, §6.7). Then `close_payment` (§4.7): `BILL_PAYMENT_ZOMBIE_FAILED`, details `reason` = `payer_deleted` \| `consent_ended` \| `window_closed`, session FAILED, lock released. The user, if still a member, is told: "This bill was not paid. Please start again if you still want to pay it." |
| `reconcile` fails or raises | Session stays in EXECUTION; admin alert |

**Required tests** (simulator journal, injected clock). In each of the first six, no `POST /payment` is sent after the event: consent withdrawn after queueing; consent expired after queueing; payer deleted after queueing; task queued at 22 h 59 min and run at 23 h 01 min; the process stalled between steps 6 and 7 until `not_after`; the original request surfacing as SUCCESS between queueing and running (audited once). Then: consent provider unreachable, then back (one send, on the later run); a crash more than 60 seconds before the resubmission (it succeeds with a fresh `reverified_at`, where v1.3 failed with `MOD_CONSENT_STALE`); an admin-review `BILL_PAYMENT` task is never sent.

#### 6.4.2 The recovery claim and the no-send decision (v1.5)

The Redis lock (§6.1.1) expires after 10 minutes, so two workers can overlap. In v1.4 worker A could read NOT_FOUND and stall; worker B could then store PENDING; and A, still holding its old answer, told the module "not executed", which released the reservation. The closing transaction looked only at state and key and let it through.

**Claim.** Before a worker asks BBPS about a session, it takes the session for itself:

```sql
UPDATE supervisor_sessions
SET recovery_claim = $my_claim, recovery_claimed_at = $now, healer_poll_count = healer_poll_count + 1
WHERE session_id = $1 AND family_id = $2 AND fsm_state = 'EXECUTION'
  AND (recovery_claim IS NULL OR recovery_claimed_at < $now - INTERVAL '10 minutes')
  AND (send_until IS NULL OR send_until < $now - INTERVAL '60 seconds')                     -- v1.6: nobody can still send
  AND NOT EXISTS (SELECT 1 FROM offline_task_queue q WHERE q.family_id = $2 AND q.task_type = 'ADMIN_OVERRIDE'
                  AND q.payload->>'session_id' = $1::text AND q.status IN ('pending','processing'))
RETURNING no_send_decided_at;
```

- `$my_claim` is a fresh UUID per worker and session.
- **An answer is only worth something to the current claim.** Storing a BBPS answer, queueing a task, sending and deciding all start with `SELECT … FOR UPDATE` on the session and stop if `recovery_claim` is no longer `$my_claim`. The worker then drops its answer; the new holder has asked again. **Positive evidence is the exception (v1.7):** see below.

**Evidence outlives the claim (v1.7).** An answer that says BBPS has the payment (PENDING, SUCCESS or FAILED), from a send or from a status poll, is stored even when the worker's claim is gone, provided it was validated for this very family, session and key (a KEY_REF_MISMATCH is not evidence):

```sql
UPDATE supervisor_sessions
SET provider_seen_at = COALESCE(provider_seen_at, $now), bbps_transaction_ref_id = COALESCE(bbps_transaction_ref_id, $ref)
WHERE session_id = $1 AND family_id = $2 AND idempotency_key = $key;
```

Dropping it was wrong: A polls PENDING and stalls, B polls NOT_FOUND, A comes back before B decides and throws away the only sign that BBPS knew the payment. The former owner does nothing else: it queues no task, tells the module nothing and closes nothing. The current owner sees the mark under the row lock, where the no-send decision and the closing transaction both look. If the session has already been closed as not paid, the late evidence raises the critical FIN_012 alert. NOT_FOUND, a timeout and an error are never stored this way.

**Release (v1.6).** A finished worker gives the claim back, both columns together (`chk_recovery_claim`, Data Model §3.7), and only its own:

```sql
UPDATE supervisor_sessions SET recovery_claim = NULL, recovery_claimed_at = NULL
WHERE session_id = $1 AND family_id = $2 AND recovery_claim = $my_claim;      -- 0 rows: no longer ours, change nothing
```

**The send interval (v1.6).** A claim that lasts ten minutes from when it was taken does not cover a dispatch that starts in its tenth minute, and an admin can replace a claim at any time (§11.3). So the right to send has its own end, `send_until`, written under the session row lock in the same transaction that permits the send: Phase 1 (§4.2) and step 6 of the gate (§6.4.1).

- The dispatch's `deadline_at` **is** `send_until`. The DPI Gateway reads the clock immediately before it writes to the socket and refuses at or after that moment (Module Registry §6.2).
- Until `send_until` + 60 seconds nobody else acts on the session: the claim above is refused, and an override that is already stored waits (§11.3). The 60 seconds cover clock differences and a request that is still on its way to BBPS.
- The interval orders workers whose clocks run. It says nothing about a process that is frozen **after** the Gateway's last clock check; that is what the send permit is for (§6.4.3, v1.7).

**Taking over an abandoned task (v1.6).** A worker that dies after step 6 leaves its resubmission task in `processing`. No queue query selects such a task, and the zombie sweep queues no second one while it is open. So the claim statement is followed, in the same transaction, by:

```sql
UPDATE offline_task_queue SET status = 'pending', retry_count = retry_count + 1, next_retry_at = $now
WHERE family_id = $2 AND task_type = 'BILL_PAYMENT' AND payload->>'resubmit' = 'true'
  AND payload->>'session_id' = $1::text AND status = 'processing';
```

- This is safe because the claim was obtained: the old holder can no longer conclude or close. A request of its own that may still leave blocks the new send through its permit (§6.4.3, v1.7).
- Being `pending` again permits nothing. The task runs the **whole** gate of §6.4.1 from step 0: a new claim, a new status poll, the window, the payer, a new CONSENT_REVERIFY. If the lost worker's request did reach BBPS, step 2 sees it and nothing is sent. If the status API still says NOT_FOUND, the first sender must have finished or ended (§6.4.3); then a second request carries the original key inside the provider's window, and BBPS returns the first result if there is one (§5.5).
- A sweep that gets SUCCESS, FAILED or PENDING sets the task to `cancelled`, in the transaction that stores the answer.
- `max_retries` still holds: at the limit the task becomes `failed_permanent` with a critical alert, no further resubmission is queued for that session, and the session stays open for BBPS or an admin to settle.

**The no-send decision.** Before anything is told to the module, in one short transaction:

```sql
UPDATE supervisor_sessions SET no_send_decided_at = $now
WHERE session_id = $1 AND family_id = $2 AND fsm_state = 'EXECUTION' AND idempotency_key = $key
  AND recovery_claim = $my_claim AND provider_seen_at IS NULL AND send_permit IS NULL             -- v1.7, §6.4.3
  AND $polled_at > GREATEST(execution_started_at, send_until, send_ended_at) + $visibility_bound;   -- v1.9: an INTERVAL, or NULL
                                          -- 0 rows: refused, nothing is told to the module. NULL refuses every time
```

`$polled_at` is the time **before** this worker sent the status request that answered NOT_FOUND, under this claim. An answer from a poll that started while a permit was live, or before the visibility bound had passed since the latest possible send, proves nothing and is refused here, however late the decision itself is taken (v1.8).

Then `reconcile(outcome='not_executed')`, then the closing transaction. Both evidence and decision are written to the same locked row, so one of them is first:

| First | Then |
|---|---|
| BBPS has reported the payment (`provider_seen_at`) | The decision is refused. Ledger, reservation, session and lock are untouched |
| The decision (`no_send_decided_at`) | No worker polls or sends again. A worker that claims the session and sees the mark only finishes the job: `reconcile`, then close. This is also the recovery after a crash between the steps |
| The decision, and afterwards a late answer to the original request shows that BBPS has the payment | `provider_seen_at` is stored, the closing transaction refuses (§4.7 step 3), the biller stays locked, critical alert (FIN_012). The module may already have released the reservation; register item 32 |

**Required tests** (two workers, injected clock): A reads NOT_FOUND after the cutoff and is held; the claim expires; B claims and stores PENDING; A continues: refused, the ledger row is still `pending`, the reservation is intact, no closing audit row, a second payment gets FIN_009. The same with B storing SUCCESS. SUCCESS stored, restart, confirmation poll says NOT_FOUND: no `POST /payment`, no close, alert. v1.6: A is held immediately before the socket write with its claim 9 min 55 s old: B gets no claim at 10 min 01 s; A, released before `send_until`, sends once; released after it, sends nothing. The same with an admin override stored while A is held: nothing is settled before `send_until` + 60 s. P3 killed after step 6 and before the send, and killed after the send and before the answer is stored: the task comes back, the gate runs again with a new status and consent check, consent withdrawn in between means no send, and each case ends in one outcome with one closing row. Normal release, and release by a worker whose claim was replaced, against the actual schema. Crash after the decision and before `reconcile`; crash between `reconcile` and the close: the next run finishes with one closing row and one release. v1.7: A polls PENDING (once more: SUCCESS) and is held; its claim expires; B polls NOT_FOUND; A stores its evidence; B decides: refused, no resend, no failed close, lock held.

#### 6.4.3 The send permit (v1.7)

**No upper bound on a pause is assumed.** A process can be suspended for a second or for a day between the Gateway's last clock check and the write to the socket, and then carry on. BBPS deduplicates only a key it has seen, and only for 24 hours. So a first request that BBPS never saw could leave after an override has freed the biller and the bill has been paid under a new key; and a request that wakes after the provider's window would be a new payment. No deadline prevents this. Knowing that the sender is gone does.

**Rule.** The right to send is a permit on the session row: `send_permit` (a fresh UUID) and `sender_instance` (the running process). It is given with `send_until`, under the row lock, only where none is outstanding. At most one request per payment can therefore be on its way. One permit is one write: the Gateway's HTTP client never retries or replays a BBPS payment by itself (Module Registry §6.2).

A permit ends in one of two ways, and never because time has passed or because the session was closed:

| How | Who | Meaning |
|---|---|---|
| The sender has finished: response read, or refused at the last clock check, or timed out **and the socket is closed** | The Gateway, in a `finally` block | Nothing more leaves from this permit |
| The process has ended, **confirmed** | The start wrapper (below) | The same |

```sql
-- the sender, for its own permit only; needs no recovery claim. $may_have_sent is false only when the Gateway refused
-- at the last clock check; a response, a timeout, an error and "not sure" are all true
UPDATE supervisor_sessions SET send_permit = NULL, sender_instance = NULL,
  send_ended_at = CASE WHEN $may_have_sent THEN GREATEST(send_ended_at, $now) ELSE send_ended_at END          -- v1.8
WHERE session_id = $1 AND family_id = $2 AND send_permit = $permit;

-- the start wrapper, after the runtime has confirmed that this instance is gone. System job, all families
UPDATE supervisor_sessions SET send_permit = NULL, sender_instance = NULL,
  send_ended_at = GREATEST(send_ended_at, $now)                                                               -- v1.8
WHERE sender_instance = $ended_instance;
```

**The latest possible send (v1.8).** `send_until` is when a sender must stop starting, not when it stopped. A sender that passes its last check at 22 h 59 min, pauses for 90 seconds, sends, and loses the reply has sent after `send_until`; a longer pause can use up the whole 30-minute wait before the request even leaves. So the statement that ends a permit also stores `send_ended_at`, in the same UPDATE: after the socket is closed, or after the exit is confirmed. Nothing can have left later. It is deliberately late, never early, and it never moves back.

- Every wait before a NOT_FOUND may count is the visibility bound below, from the later of `send_until` and `send_ended_at`, and needs a status poll that starts after it (§6.4.2).
- **One clock (v1.10).** Every time that a payment decision compares comes from one injectable source, `Clock.db_now()`, and is bound as a parameter. In production it asks the database (`SELECT clock_timestamp()`), so that times written by different processes can be compared; in tests it is the test clock. This covers `execution_started_at`, `send_until`, `send_ended_at`, `recovery_claimed_at`, `provider_seen_at`, `no_send_decided_at`, `$polled_at`, an override's `decided_at`, a session's `created_at` (§5.3) and `elapsed`. The Healer, the Gateway's `finally` block, the admin endpoint and the start wrapper all use it. Where a payment statement in this document still shows `NOW()` in a comparison, it is read as `$now`.
- **When it is read:** for the end of a permit, after the socket is closed or the exit is confirmed; for `$polled_at`, before the status request; for `decided_at`, before the decision is stored. A delay can then only lengthen a wait. If the database cannot be reached, there is no time and nothing is decided.
- The Gateway's last check before the write is the one exception: it compares `send_until` with its own process's clock, without a database round trip in between. The 60 seconds of §6.4.2 cover the difference.
- The operating system can go on delivering what was already written after a socket is closed or a process is killed. The Gateway sets the socket's `TCP_USER_TIMEOUT` to 30 seconds to keep that short. This limits how long unacknowledged data is retried; it says nothing about when BBPS shows the request, and no rule here relies on it.

**The visibility bound (v1.9).** `provider_visibility_bound` is the longest time from the latest possible send, as stored above, until the provider's status lookup shows the request. It is **one end-to-end figure**: delivery over the network, acceptance, processing and any delay of the lookup are all inside it. It is not counted from the arrival, which we never learn.

| Deployment | Value | On what ground |
|---|---|---|
| Phase 1, simulator | 30 minutes | Holds by construction: the simulator shows a request at once, and a test that delays it keeps the whole delay inside the bound (test strategy §5.1) |
| A real provider | **Unset** (NULL) until the bound has been established with that provider for this end-to-end meaning, and recorded with its source and date | Our 30 minutes are not a BBPS figure |

While it is unset, NOT_FOUND proves nothing at any age: no no-send decision, and no FAILED override on a NOT_FOUND. The payment stays in EXECUTION with the biller locked, and the critical alert repeats every 24 h, until BBPS gives a definite answer. This is a deployment constant, never a family setting. A resubmission inside the provider's window does not depend on it, because it carries the same key.

**While a permit is outstanding:** status polls go on and their answers are stored. SUCCESS from BBPS closes the payment as always: the money has moved, and waiting would only delay the record. Everything else waits: no resubmission, no no-send decision, no override in either direction, and no close as FAILED, not even on BBPS's own FAILED. After a resubmission that answer may belong to the earlier request, and the second one could still leave. The session stays in EXECUTION and the biller stays locked. The wait for the permit normally lasts minutes.

**Confirmed termination.** The application runs under a small start wrapper that gives each process its `INSTANCE_ID`. When a process exits, and before it starts another, the wrapper asks the container runtime which instances still exist and runs the second statement for every one that does not. Not proof: a missed heartbeat, an expired Redis lock, a closed database connection, a timeout. A frozen process looks the same in all of them.

- *A process that hangs* fails its liveness check. It also fails the check on purpose when one of its own permits is more than 2 minutes past `send_until`. The runtime kills it, the wrapper confirms the exit, and recovery continues, normally within minutes and with nobody on call.
- *The host itself is lost.* Nothing clears the permit automatically. Critical alert (FIN_011) 10 minutes after `send_until`; an operator deletes the host at the provider, sees that it is gone, and runs the wrapper's `instance-ended` command, which writes an operations log entry. An admin of the family cannot do this from the dashboard; there the override says "waiting until the earlier request can no longer be sent".
- *Phase 1 runs one host,* so the wrapper's list is complete. A second host needs the same confirmation from its own runtime before this rule holds there.

**Two different stalls:**

| The sender is held | Then |
|---|---|
| Before the last clock check, until after `send_until` | The Gateway refuses, sends nothing and ends the permit |
| After the last clock check, for any length of time | The permit stays. Nothing is settled without BBPS until the process is killed or finishes. If it wakes and sends, it is the only request still outstanding, the biller is still locked, and BBPS's answer decides |

**What is left.** The visibility bound is an assumption about the provider; if it is set and wrong, a paid bill can be closed as unpaid. Apart from that, one case needs three things together: a first request that did reach BBPS while its status still said NOT_FOUND; a resubmission frozen after its last clock check; and a runtime that fails to end that process for the more than one hour between `not_after` and the end of BBPS's window. If that sender then wakes, BBPS may take the old key for a new payment. No order of database writes can prevent it, because the write is no longer ours to stop; only ending the process does. That is why a permit survives the close of its session, why the liveness check looks at permits and not at sessions, and why an overdue permit is a critical alert even when the payment is already closed as paid.

**Required tests** (a barrier before the last clock check, a second one between it and the write): held at the second barrier, with an override to FAILED: 202, no reconcile, no closing row, biller locked, a payment under a new key gets FIN_009. Then (a) released: one `POST /payment`, closed on BBPS's answer, the contradicted override cancelled; (b) killed and confirmed: after the visibility bound and a fresh NOT_FOUND the override settles, zero `POST /payment`. The same hold across `not_after`: no resubmission, no "window closed" before the end is confirmed. Heartbeat and database connection lost while the process is only suspended: the permit stays. Killed without the wrapper's confirmation: the permit stays, alert. A stale sender ends only its own permit, not a newer one. BBPS says FAILED while a resubmission's permit is outstanding: not closed until the permit has ended. BBPS says SUCCESS then: closed at once, the permit stays and the liveness check still ends the process. **v1.8, the late send:** a resubmission passes its last check just before 23 h, is held for 90 seconds, sends, and its reply is lost; the lookup says NOT_FOUND for the next 29 minutes. A poll that still says NOT_FOUND after `send_until` + 30 min and before the end of the new wait: no decision, no closing row, no release, FIN_009 for a second payment; the later SUCCESS closes it once (exact times: test strategy §5.1). The same with the process killed right after the write and its exit confirmed, with a pause of 40 minutes, and with an admin's FAILED stored during the pause. A NOT_FOUND from a poll that started before the permit ended, used after the wait: refused. **v1.9, the boundary** (permit ends at T, bound 30 min): the request arrives at T + 20 s and is shown at T + 29 min 59 s: a NOT_FOUND polled at T + 29 min 58 s is refused, and the next poll closes as paid. In a second run the lookup is kept on NOT_FOUND, and a poll at exactly T + 30 min is refused too. With the bound unset, NOT_FOUND at T + 30 min 1 s and at T + 49 h: refused, also for an admin's FAILED, biller locked, FIN_009. A sender refused at its last check does not move `send_ended_at`.

### 6.5 Healer Backoff Schedule

| Attempt | Wait Before Retry | Cumulative Elapsed | Notes |
|---|---|---|---|
| 1st retry | 5 min (next Healer run) | 5 min | Standard Healer interval |
| 2nd retry | 10 min | 15 min | Exponential start |
| 3rd retry | 20 min | 35 min | Admin alert fired if BBPS PENDING |
| 4th retry | 40 min | 75 min |  |
| 5th retry (max) | 80 min | ~2.5 hours | If still unresolved: failed_permanent, Admin critical alert |
| failed_permanent | — | 48 hours max | offline_task_queue expiry. Admin must manually resolve. |

> ⚠ WARNING: AUDIT_LOG_WRITE tasks do not follow the standard backoff schedule. They retry on every Healer run (every 5 min) up to max_retries=10, because they represent confirmed payments without a paper trail. If they hit max_retries, the alert is CRITICAL — not just HIGH.

## 7. Zombie State Classification & Recovery Decision Tree

### 7.1 Zombie Definition

A zombie transaction is any supervisor_session with fsm_state = 'EXECUTION' whose execution_started_at is more than 5 minutes in the past (v1.4; it was updated_at, which moves with every poll). The 5-minute threshold is derived from: BBPS typical response time (<3 seconds) + network jitter budget (60 seconds) + Healer detection latency (5-minute cron interval) = practical detection point.

> 🔴 CRITICAL: A zombie does not necessarily mean money was lost. It means the system does not yet know the outcome. The Healer's job is to query BBPS and convert the zombie to a known outcome (SUCCESS or FAILED). Admin intervention is only required when the Healer cannot determine the outcome after exhausting retries.

### 7.2 Zombie Classification by Elapsed Time

| Elapsed Time | Classification | BBPS Status Expected | Healer Action | Admin Notified? |
|---|---|---|---|---|
| 5–30 min | Fresh zombie | BBPS PENDING or SUCCESS | Poll BBPS. Act on response. Wait if PENDING. | No |
| 30 min–4 hours | Extended zombie | BBPS PENDING or FAILED | Poll BBPS. Alert Admin. Continue polling every 5 min. | Yes — High priority |
| >4 hours | Critical zombie | BBPS PENDING | v1.4: stays in EXECUTION, lock held. Critical Admin alert. Keep polling (§7.4). | Yes — Critical alert, repeated every 24 h |
| >48 hours | Expired zombie | BBPS records may have expired | v1.4: the session still stays in EXECUTION; time closes nothing. Manual reconciliation through §11.3. | Yes — Emergency escalation |

### 7.3 Full Decision Tree

```text
Is fsm_state = 'EXECUTION' AND execution_started_at < NOW() - 5 min?
│
└── YES (zombie detected)
    │
    ├── Query BBPS status
    │   │
    │   ├── SUCCESS → Queue AUDIT_LOG_WRITE (P1). Healer resolves next run.
    │   │
    │   ├── FAILED → Mark session FAILED. Release lock. Notify user.
    │   │           Log BILL_PAYMENT_ZOMBIE_FAILED in audit.
    │   │
    │   ├── PENDING →
    │   │   ├── elapsed < 30 min  → Wait. Healer re-checks in 5 min.
    │   │   ├── elapsed 30–240 min → Alert Admin (High). Keep polling.
    │   │   └── elapsed > 240 min  → Alert Admin (Critical). Stay in EXECUTION, lock held, keep polling.
    │   │
    │   ├── NOT_FOUND, provider_seen_at set → Alert Admin (Critical). No resend, no close (§7.4).
    │   │
    │   ├── NOT_FOUND, never seen by BBPS →
    │   │   ├── elapsed < 23 hours → Queue resubmission (same idempotency_key); the gate of §6.4.1
    │   │   │                        decides when it runs: send, wait, or close without a send.
    │   │   └── elapsed ≥ 23 hours → Close without a send (§6.4.1). Notify user to retry fresh.
    │   │
    │   └── EXCEPTION (BBPS unreachable) →
    │       ├── poll_count < 3 → Wait. Try again next run.
    │       └── poll_count >= 3 → Alert Admin. BBPS outage suspected.
    │
    └── Resource lock status
        ├── Lock held, session FAILED → Release lock now.
        └── Lock held, session SUCCESS_CONFIRMATION → Release lock now (stale).
```

### 7.4 A payment that stays pending (v1.4)

Founder ruling, 2026-12-30: **keep it open and alert the admin.** Once BBPS has reported a payment, only three things close it: BBPS says SUCCESS, BBPS says FAILED, or an admin overrides (§11.3). Elapsed time never does.

- **What the family sees.** The biller stays locked: a new payment to it is refused with FIN_009. The payer and the admins see the payment as "being verified", not as failed. Other billers are not affected.
- **`provider_seen_at`** (Data Model §3.7) is set the first time BBPS reports the payment as PENDING, SUCCESS or FAILED, whether in the answer to the payment request (v1.5: the module's `executed_unconfirmed` side effect then says `provider_acknowledged: true`, with the BBPS reference if there was one, Module Registry §6.3; a timeout says `false` and sets nothing) or to a status poll, and is never cleared. A NOT_FOUND after that is a contradiction and goes to the admin.
- **Alerts.** High at 30 minutes, once. Critical at 4 hours, then once every 24 hours until the payment is closed. The payer gets one message at 4 hours.
- **Polling** continues on every Healer run, least recently polled first, so that a few stuck payments cannot starve new ones (§6.1.2).
- **A payer who has deleted their account.** The nightly purge waits for the payment to close (Data Model §7.1), so a payment that stays pending also delays the erasure. The critical alert says so when it applies; the admin override ends the wait.

**The cost is accepted:** the biller stays blocked until somebody finds out what happened. A blocked biller can be undone; a second payment may not be.

**Required tests** (injected clock, a payment that stays pending): at 4 h, 24 h and 49 h the session is in EXECUTION, the lock is held, a second payment to the biller gets FIN_009, and no closing audit row exists; SUCCESS after 5 h closes it with exactly one `BILL_PAYMENT_EXECUTED`; PENDING and then NOT_FOUND at 1 h and at 24 h sends nothing and closes nothing; an admin override to FAILED closes it once and frees the biller; the critical alert is sent once per 24 h, not once per run.

## 8. Refund Policy & Auto-Initiation Rules

### 8.1 The Core Refund Question

When money leaves a user's account but BBPS cannot confirm successful bill payment, two outcomes are possible: BBPS initiates a refund automatically (the common case for their internal failures), or the money is in a disputed state requiring manual intervention. FamilyLifeOS does not directly initiate UPI refunds — that is handled by the UPI PSP (Payment Service Provider, typically the user's bank). FamilyLifeOS tracks refund status and surfaces it to Admin.

### 8.2 Refund Decision Matrix

| Scenario | BBPS Response | Refund Initiator | FamilyLifeOS Action | Timeline |
|---|---|---|---|---|
| Payment succeeded, bill paid | 200 SUCCESS + txn_ref | N/A | Log success. No refund. | Immediate |
| BBPS rejects, debit not made | 4xx FAILED (pre-debit) | N/A | Mark FAILED. Inform user. | Immediate |
| BBPS error after debit | 5xx after debit confirmed | BBPS auto-refund (T+1–3 days) | Log FIN_012. Track refund_ref_id. Notify user to expect refund. | 3–5 business days |
| Zombie: BBPS PENDING > 4h | PENDING (no resolution) | Admin initiates via BBPS dispute | Alert Admin. Provide session details + idempotency key. | Admin action required |
| BBPS SUCCESS, audit log failed | 200 SUCCESS (confirmed) | N/A — payment succeeded | Healer writes audit log (P1). No refund needed. | 5–10 min (Healer) |
| Bank debit + BBPS NOT_FOUND | NOT_FOUND | BBPS/Bank (varies) | Alert Admin with FIN_012. Provide transaction details for dispute. | Admin + Bank dispute |

### 8.3 Refund Tracking in the System

```sql
-- When BBPS initiates a refund, log it as a separate audit event
-- The Healer polls for refund completion and logs the final status

-- Audit log entry for refund initiated:
INSERT INTO audit_log (
  action = 'BILL_PAYMENT_REFUND_INITIATED',
  details = '{
    "original_transaction_ref_id": "BBPS-TXN-2847001",
    "refund_ref_id": "BBPS-REF-9012345",
    "amount_paise": 284700,
    "expected_credit_date": "2026-02-24",
    "initiated_by": "BBPS_AUTO"
  }',
  fsm_exit_state = 'FAILED'  -- the original payment failed
)

-- Audit log entry when refund completes:
INSERT INTO audit_log (
  action = 'BILL_PAYMENT_REFUND_COMPLETED',
  details = '{
    "refund_ref_id": "BBPS-REF-9012345",
    "credited_at": "2026-02-24T14:22:00Z"
  }',
  fsm_exit_state = 'SUCCESS'  -- the refund itself succeeded
)
```

> ⚠ WARNING: FamilyLifeOS tracks refunds but does not initiate them. Refund initiation is the responsibility of the UPI PSP. Admin's role is to provide the user with correct reference numbers and escalation paths for the dispute.

## 9. Concurrent Payment Prevention

### 9.1 The Problem

Two admins (or one admin with two open app sessions) could attempt to pay the same BESCOM bill simultaneously. Without a lock, both payments could succeed — doubling the bill payment and depleting the bank balance. The resource_lock table (Data Model §3.7) is the mechanism that prevents this.

### 9.2 Resource Lock Protocol for Payments

> ℹ v1.2: the lock table is Data Model v1.3 §3.11 (`resource_lock`: lock_id, family_id, resource_key, session_id, acquired_by, acquired_at, released_at, release_reason). Acquire is the INSERT with `ON CONFLICT … WHERE released_at IS NULL DO NOTHING` shown below; release is `UPDATE resource_lock SET released_at = NOW(), release_reason = … WHERE session_id = $1 AND released_at IS NULL`. Wherever this document's code blocks say `DELETE FROM resource_lock`, execute that UPDATE. Rows are never deleted by the payment path; the cleanup job purges released rows after 7 days.

```sql
-- The resource_key format for BBPS payments: 'BBPS_' + biller_id
-- Example: 'BBPS_BESCOM_KA_001'

-- Gate G2: Acquire lock (UPSERT-based, relies on unique partial index)
-- Data Model v1.3 §3.11: UNIQUE (family_id, resource_key) WHERE released_at IS NULL

INSERT INTO resource_lock (
  family_id, resource_key, session_id, acquired_by, acquired_at
) VALUES (
  $family_id, 'BBPS_BESCOM_KA_001', $session_id, $user_id, NOW()
)
ON CONFLICT (family_id, resource_key) WHERE released_at IS NULL
DO NOTHING;  -- returns 0 rows if conflict

-- Check if insert succeeded (0 rows = lock held by another session)
IF rows_affected == 0:
  -- Lock held: inform user
  RAISE FIN_009  -- 409 Conflict
  -- Include in error: which admin holds the lock, session started at
```

### 9.3 Lock TTL and Stale Lock Detection

- Active resource locks older than 30 minutes are considered stale (normal payment takes <30 seconds)
- Healer checks for stale locks on every run: SELECT * FROM resource_lock WHERE acquired_at < NOW() - INTERVAL '30 min' AND released_at IS NULL
- If the associated session is in SUCCESS_CONFIRMATION, FAILED, or ABORTED: release the stale lock immediately
- If the associated session is in EXECUTION: this is a zombie — process via §6.4 zombie recovery before releasing. v1.4: the lock is held for as long as the session is in EXECUTION, however old it is (§7.4)
- Alert Admin if stale lock detected, regardless of resolution outcome

### 9.4 What Is and Is Not Locked

| Scenario | Lock Key | Allowed? |
|---|---|---|
| Admin A paying BESCOM while Admin B paying BESCOM | 'BBPS_BESCOM_KA_001' | ❌ Blocked — same resource key. Admin B gets FIN_009. |
| Admin A paying BESCOM while Admin B paying Airtel | 'BBPS_BESCOM_KA_001' and 'BBPS_AIRTEL_001' | ✅ Allowed — different resource keys. Both can proceed concurrently. |
| Admin A paying BESCOM while Spouse paying BESCOM | 'BBPS_BESCOM_KA_001' | ❌ Blocked — same family, same biller. Spouse gets FIN_009. |
| Family A paying BESCOM while Family B paying BESCOM | 'BBPS_BESCOM_KA_001' per family_id | ✅ Allowed — resource_lock is scoped to family_id. Different families are isolated. |

## 10. Financial Error Code Taxonomy

### 10.1 FIN Error Codes

All financial errors use the FIN_ prefix. The code is included in the audit log details, surfaced to the Admin dashboard, and (in user-friendly form) shown to the user. Raw error codes are never shown to end users.

| Code | Name | Retryable? | Money Moved? | User Message (English) | Healer Action |
|---|---|---|---|---|---|
| FIN_001 | BBPS timeout | Yes | Unknown | Payment is taking longer than usual. We're checking the status. | Zombie recovery §6.4 |
| FIN_002 | BBPS rate limit (429) | Yes (delayed) | No | Too many requests. Your payment will be retried in a few minutes. | Queue with backoff §6.5 |
| FIN_003 | Biller not found (404) | No | No | This bill couldn't be found. Please check your account number. | None — terminal |
| FIN_004 | Duplicate key ACK | N/A | Done | Payment already processed. ✅ | Write audit log if not written |
| FIN_005 | Insufficient balance | No (this session) | No | Your bank balance is too low for this payment. | None — terminal |
| FIN_006 | Stale balance / AA fetch failed | Yes | No | Couldn't verify your balance. Payment paused for safety. | Queue CONSENT_REFRESH |
| FIN_007 | AA consent expired | After renewal | No | Your bank connection needs renewal. Tap here to reconnect. | Route to consent renewal |
| FIN_008 | Biometric auth failed | Yes (user retry) | No | Fingerprint not recognised. Please try again. | None — user retries |
| FIN_009 | Resource lock conflict | After lock releases | No | A payment to this biller is already in progress. | Stale lock check §9.3 |
| FIN_010 | Audit log write failure | Yes (Healer) | Yes | Payment sent. Finalising records. You'll be notified shortly. | AUDIT_LOG_WRITE P1 §6.3 |
| FIN_011 | Zombie transaction | Via Healer | Unknown | Your payment is being verified. We'll update you shortly. | Zombie recovery §6.4 |
| FIN_012 | Debit confirmed, no ACK | No (admin review) | Yes | Payment status unclear. Admin has been notified. No further action needed. | Admin alert + BBPS dispute |
| FIN_013 | Daily limit exceeded | No | No | This payment exceeds your daily limit. Ask your family admin to review. | None — terminal |
| FIN_014 | Session rehydration failed | Yes | No | Session expired. Please approve the payment again. | Rehydrate from PG journal |
| FIN_015 | Refund confirmed | N/A | Reversed | Your refund of ₹X has been credited. ✅ | Log BILL_PAYMENT_REFUND_COMPLETED |

### 10.2 Hindi User Messages (Key Errors)

High-frequency errors must have verified Hindi translations. These are the top 4 by expected occurrence:

| Code | Hindi Message |
|---|---|
| FIN_001 | भुगतान में सामान्य से अधिक समय लग रहा है। हम स्थिति जांच रहे हैं। |
| FIN_005 | आपके बैंक खाते में पर्याप्त शेष राशि नहीं है। |
| FIN_007 | आपका बैंक कनेक्शन नवीनीकरण के लिए आवश्यक है। पुनः जोड़ने के लिए यहाँ दबाएं। |
| FIN_009 | इस बिलर को भुगतान पहले से प्रगति में है। |

All other Hindi translations to be completed as part of UX_Error_Message_Library.md (P1, Week 3).

## 11. Manual Escalation Protocol

### 11.1 When Admin Intervention Is Required

Most failure scenarios are handled automatically by the Healer. Admin intervention is reserved for cases where the automated system cannot determine the ground truth — typically because BBPS is unreachable for an extended period, or the debit/credit state is genuinely ambiguous.

| Trigger | Alert Level | Information Provided to Admin | Admin Actions Available |
|---|---|---|---|
| FIN_012: Debit confirmed, no BBPS ACK | 🔴 Critical | session_id, idempotency_key, transaction_ref_id (if known), amount, biller, timestamp, bank statement screenshot link | 1. Submit BBPS dispute with provided refs<br>2. Contact bank for UPI dispute<br>3. Mark as 'Manually Resolved'<br>4. Override session status |
| FIN_011: Payment pending > 4 hours (v1.4: still open, biller locked) | 🔴 Critical | session_id, elapsed time, BBPS poll count, last BBPS response, idempotency_key | 1. Manually query BBPS portal and the bank statement<br>2. If the outcome is certain, override the session to SUCCESS or FAILED (§11.3)<br>3. Otherwise wait: the Healer keeps polling |
| AUDIT_LOG_WRITE: failed_permanent (10 retries) | 🔴 Critical | session_id, payment details, BBPS confirmation, Healer retry log | 1. Manually insert audit log entry<br>2. Run hash chain verification after<br>3. Confirm chain integrity to Admin |
| Stale resource lock > 30 min | 🟠 High | lock details, session status, acquiring user | 1. If session terminal: release lock<br>2. If zombie: trigger manual Healer run |
| Healer: BBPS unreachable > 15 min (3 polls) | 🟠 High | BBPS endpoint status, affected session count | 1. Check BBPS status page<br>2. Hold affected sessions; override (§11.3) only one whose outcome is certain |

### 11.2 Admin Dashboard: Financial Safety View

The Admin must have a dedicated Financial Safety section in the dashboard showing:
- Active resource locks: family, biller, acquired_by, elapsed time
- Sessions in EXECUTION > 5 min: session_id, amount, biller, elapsed, Healer poll count
- Pending AUDIT_LOG_WRITE tasks: count, oldest task age
- failed_permanent queue items: list with details and resolution actions
- FIN_012 incidents: list with BBPS dispute filing status
- 24-hour transaction summary: total amount processed, success rate, failure breakdown by code

### 11.3 Manual Override: Session Status

```sql
-- Admin manual override — only available to ADMIN role via secure dashboard endpoint
-- Requires: fresh biometric auth + reason text (min 20 chars)
-- Triggers: mandatory audit log entry in the same transaction as the status change

POST /api/v1/admin/sessions/{session_id}/override
{
  'new_status':        'FAILED' | 'SUCCESS_CONFIRMATION',  -- only two valid overrides
  'reason':            'BBPS dispute filed. Ref DISP-2026-001. Refund expected T+3.',
  'biometric_token':   '<fresh biometric proof>',
  'admin_user_id':     '$admin_user_id'
}

-- Server-side implementation (v1.5; MUST follow this exact order). v1.4 closed only the kernel's rows: the module's
-- ledger stayed 'pending' and its reservation stayed taken for ever.

-- Step 1: validate. Admin of this family, fresh passkey, reason of 20 characters or more.

-- Step 2: store the decision. One short transaction:
BEGIN;
  SELECT fsm_state, idempotency_key FROM supervisor_sessions WHERE session_id = $1 AND family_id = $2 FOR UPDATE;
    -- not in EXECUTION            -> ROLLBACK, 409 "already resolved as ..."
    -- an open ADMIN_OVERRIDE task -> ROLLBACK, 409 (same outcome: "already in progress")
  INSERT INTO offline_task_queue (family_id, user_id, task_type, payload) VALUES ($2, $admin_user_id, 'ADMIN_OVERRIDE',
    {session_id, idempotency_key, new_status, admin_user_id, reason,           -- reason: register item 26
     decided_at: $decided_at})   -- v1.10: Clock.db_now(), read once when the passkey has been verified, before this transaction
    RETURNING task_id;                                                           -- v1.6: -> $task_id
  UPDATE supervisor_sessions SET recovery_claim = $task_id, recovery_claimed_at = $now
    WHERE session_id = $1 AND family_id = $2 RETURNING send_until;               -- v1.6: -> $send_until
COMMIT;   -- every Healer worker has now lost its claim (§6.4.2). From here a restart finishes the job, not the admin.

-- Steps 3 to 5 run at once in the request, and again from the queue (P1) until the task is closed.
-- v1.7: and not while a send permit is outstanding (§6.4.3), unless BBPS itself says SUCCESS at Step 3.
-- v1.8: FAILED frees the biller, so it also waits until the visibility bound has passed since the latest possible send (§6.4.3),
--   and Step 3 then polls again. v1.9: this holds for every FAILED on a NOT_FOUND. With the bound unset such a FAILED is not
--   settled: task 'cancelled', the admin is told that BBPS has to confirm it first. If that send was later than the admin's decision (send_ended_at >= payload.decided_at; v1.10, never the task's created_at), the
--   admin's evidence is older than the request: NOT_FOUND -> continue; PENDING -> task 'cancelled', the admin is shown the
--   answer and decides again; unreachable -> next run. SUCCESS_CONFIRMATION waits for the permit only.
-- v1.6: but not before $send_until + 60 s (§6.4.2). A worker may have been permitted to send a moment ago, and losing
--   its claim does not stop a request that is about to leave. Until then the endpoint answers 202 "decision stored,
--   being settled" and next_retry_at is set to that moment. Nobody can get a new permission after Step 2,
--   because the claim is gone and the open task refuses new claims.

-- Step 3: ask BBPS once more, no lock held. A definite answer that contradicts the admin (SUCCESS against FAILED, or
--   FAILED against SUCCESS) -> store it (provider_seen_at), task 'cancelled', nothing closed, show the admin the answer.
--   Same answer, PENDING, NOT_FOUND or unreachable -> continue, except as said above (v1.8): this is what the admin's judgement is for.

-- Step 4: settle the module: reconcile(idempotency_key, session_id, family_id, user_id, intent_code,
--   outcome = 'executed' for SUCCESS_CONFIRMATION | 'failed' for FAILED, external_ref, occurred_at) (Module Registry §6.7).
--   ok (also when the module already has this outcome) -> continue.
--   raises (the module already recorded the other outcome, or never recorded a payment that is said to have succeeded)
--     -> task 'cancelled', nothing closed, session stays in EXECUTION, lock held, the admin sees what is recorded.
--   timeout or crash -> the task stays open; the next run repeats from Step 3.

-- Step 5: close with close_payment (§4.7): claim = $task_id, user = the admin, action = 'ADMIN_SESSION_OVERRIDE',
--   details = {session_id, new_status, reason, biometric_verified: true}, exit_state = map_exit_state(new_status):
--   'SUCCESS_CONFIRMATION' -> 'SUCCESS', 'FAILED' -> 'FAILED' (never copied, Data Model §3.7).
--   AFTER its COMMIT: release the resource lock, reason 'admin_override'. A crash in between: §9.3 releases it.

-- Step 6: Alert all family Admins (outside transaction — notification is non-atomic)
notify_all_admins(family_id=$family_id,
  message='Session override by ' + admin_name + ': ' + reason)
```

> ⚠ WARNING: The lock on the family's chain head (v1.4: taken after the session, task and resource-lock rows, §4.7) is what makes the hash chain safe under concurrency. Without it, a simultaneous Healer write could insert between our fetch and our INSERT, causing our entry to reference a now-stale previous_hash. The FOR UPDATE lock forces the Healer to wait until this transaction commits.

**A cancelled override** (Step 3 or 4) also releases the claim, with `$task_id` as the claim (§6.4.2), so that the Healer can go on (v1.6).

**Restart.** Whatever the crash point, repeating Steps 3 to 5 is harmless: `reconcile` with the same outcome changes nothing, and the closing transaction appends nothing once the session has left EXECUTION. The result is one module outcome, one release or none, and one audit row.

**Required tests:** FAILED with a `pending` ledger row, SUCCESS with a `pending` ledger row, FAILED with no ledger row; each also with a kill after Step 2, after Step 4 and after the COMMIT of Step 5, then recovery by the Healer. The module already final with the other outcome: nothing closed, biller locked. Two admins choosing different outcomes at once: one 409. BBPS answering SUCCESS at Step 3 against FAILED: not closed as failed. v1.10, FAILED with PENDING at Step 3: `decided_at` before or equal to `send_ended_at` cancels the task, `decided_at` after it settles, whatever the task's `created_at` says. Override stored while a permitted send has not left yet: §6.4.2.

> ⚠ v1.4, overriding a pending payment to FAILED. This frees the biller, and the Healer stops asking BBPS about the payment. If BBPS completes it afterwards, the bill can be paid twice and nobody is told. The dashboard therefore shows, before the passkey prompt, the last BBPS answer and its time, and this text: "BBPS may still complete this payment. Mark it as failed only if BBPS or your bank has confirmed that no money was taken." The reason text names that source.

## 12. Q&A

| Asked By | Question | Answer |
|---|---|---|
| Engineering | Why is Phase 2 a DB transaction instead of two separate writes? | Because the audit log and the session status update must be atomic. If we write the audit log and then the server crashes before updating the session, the session stays in EXECUTION and the Healer will try to write the audit log again — creating a duplicate entry. Wrapping both in one COMMIT prevents this. |
| Engineering | What prevents two Healer instances from processing the same zombie simultaneously? | The Redis lock (§6.1.1) normally prevents it. If both run anyway, the closing transaction (§4.7) locks the session row; the second instance waits there, then sees that the session is no longer in EXECUTION and writes nothing. This is safe because the Healer is idempotent — the same action twice produces the same result. |
| Engineering | Can the Healer ever trigger a new payment? | No. The Healer can re-submit a payment with the same idempotency_key within BBPS's 24-hour window (if the original submission was never received by BBPS and the resubmission gate of §6.4.1 passes). It cannot approve a new payment, change the amount, or generate a new idempotency key. Any new payment requires fresh biometric approval from the user. |
| Finance/Legal | If a payment succeeds but the audit log is temporarily missing (FIN_010), is there a gap in the legal record? | No. The payment is logged as AUDIT_LOG_WRITE in the offline_task_queue with full payload. The Healer resolves this within 5–40 minutes. The audit log entry is written with the original timestamp of the BBPS response, not the Healer write time. The hash chain is reconstructed correctly. There is a brief gap in the chain but it is always filled within the queue's 48-hour expiry. |
| Finance/Legal | Who is liable if BBPS confirms payment but the user claims they never paid? | The audit log hash chain (with BBPS transaction_ref_id) is the non-repudiation record. Under the IT Act (India), cryptographically-signed digital logs are admissible. The BBPS transaction_ref_id can be verified against NPCI's records independently. FamilyLifeOS is not a payment processor — it is a front-end to BBPS. Liability resolution is between the user's bank (UPI PSP) and BBPS. |
| Operations | The Healer runs every 5 min. What if a Healer run takes longer than 5 minutes? | The Healer must be implemented as a non-overlapping cron: the next run starts only after the previous one completes. Implementation: use a distributed lock (Redis SETNX with 10-minute TTL) at the start of each Healer run. If the lock is held, skip this run. Alert if Healer runs consistently take >3 minutes (approaching the 5-minute interval). |
| Operations | What if the Healer itself crashes mid-run? | Healer operations are idempotent. All DB writes are in transactions. If the Healer crashes mid-run, the next run will re-process the same tasks (they are still in 'pending' status). The FOR UPDATE lock will have been released by the crash. No double-execution occurs because BBPS idempotency keys and DB-level status checks prevent it. |

— End of Tech_Spec_Financial_Transaction_Safety_v1.1 —
