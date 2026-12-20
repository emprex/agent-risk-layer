# ENKYRON — SOC Section 03 post-training engineering audit

**Date:** 2026-12-20  
**Training ticket:** `ARL-2026-000017` (owner reported CLOSED and ARCHIVED; this document does not read or modify the live DB)  
**Baseline:** GitHub `main` `88da9ba4e0d71e67581e3856b9ae7fc90396d187`  
**Tracking:** [#646](https://github.com/emprex/agent-risk-layer/issues/646)  
**Status:** audited code boundaries and implementation plan; **NOT** a claim that missing capabilities are implemented.

## Product boundary

ENKYRON is the ARL professional service desk for client tickets, work notes,
incident/assessment workflow, communications and accountable human decisions.
Wazuh, Splunk, Elastic or other customer security systems supply security telemetry.
Do not make ENKYRON a second SIEM, EDR or SOAR. Internal Training remains an
administrative ticket type; synthetic exercises must never become actual incidents.

## Audit of current source on main

| Capability | Verified source | Current state | Post-course engineering action |
| --- | --- | --- | --- |
| Ticket intake and workflow | `desktop/enkyron-ticket-intake.mjs` | Real local PostgreSQL ticket creation and chronological events; reviewed status changes, archive/restore and routine Internal Training shortcut exist. No external-email-origin ticket creation is implied. | Preserve, regression-test. Avoid redoing Section 02 UX. |
| Qualification | `desktop/enkyron-ticket-triage.mjs` | 13 request categories; impact/urgency low, medium, high; priority low, normal, high, critical; human-confirmed append-only review. Internal Training allows optional rationale. | Reuse and verify correct production-ticket behaviour. |
| Work Notes | `desktop/enkyron-ticket-note-drafts.mjs`; `desktop/enkyron.py` | Draft storage and version checks exist, human save remains distinct. | Manual GUI acceptance for prior improvements; do not overengineer minor mouse-wheel selection incident. |
| Ticket actions | `desktop/enkyron-ticket-actions.mjs` | Existing append-only actions with `todo`, `blocked`, `done`. | Reuse as follow-up actions; do not equate `done` with verified technical containment. |
| Duplicate ticket evidence | `desktop/enkyron-ticket-intake.mjs` | `reviewDeskDuplicateEvidence` is READ ONLY; exact event, owner and scope comparison. It does not link or close tickets. | Implement persistent duplicate-to-primary linkage and duplicate-only guarded closure, subject to migration design/preflight. |
| Analyst assignment and acknowledgement | `desktop/enkyron-ticket-intake.mjs`; `desktop/enkyron.py` | Local-operator assignment; GUI explicitly says assignment/automation is NOT human acceptance. | Multi-user identity and explicit receiver acknowledgement before implementing live handover. |
| Role permissions | `desktop/enkyron-access-policy.mjs` | Deterministic policy contract exists; file explicitly states NO authenticated service boundary or real desktop enforcement. | Design authentic principals, organisation/team scoping, approval provenance and server-side enforcement. L1–L5 titles must not confer authority by themselves. |
| Assessment authority | `desktop/enkyron-ticket-scope-review.mjs`; `desktop/enkyron-ticket-controls.mjs` | Frozen assessment scope review and canonical control review exist; documentary review does NOT grant testing authority. | Reuse, never bypass for SOAR or production action. |
| Mail | `desktop/enkyron-mail-service.mjs` | Separate local mail access and human-confirmed send controls; not a remote multi-user authentication service. | Audit existing retry/ambiguous-outcome behaviour before changes; do not claim universal idempotency. |

## New Section 03 operational cases — findings and gaps

| ID | Training scenario | Safe operational requirement | Implementation boundary |
| --- | --- | --- | --- |
| ENK-EDR-01 | EDR action PENDING; heartbeat stale; containment unverified | Record command requested, agent acknowledgement, actual target, execution outcome, independent containment confirmation, source event/time. | Prefer small reusable evidence review attached to existing ticket/action records, not new ticket status. Must never infer success from a sent job. |
| ENK-SIEM-01 | Disputed session Z4 with payout change | Retain cross-source event IDs, verified time and session relationship; initiate urgent human review of sensitive change. | Shared public IP alone cannot attribute a person; avoid auto-execution. |
| ENK-SIEM-02 | 62 events generated, 62 pending at collector, none searchable | Distinguish source events, ingestion state, indexed/searchable records and missing data. | Initially Work Note + existing actions; optional concise workbook only if validated UX need. |
| ENK-SPLUNK-01 | Wrong search window 09–10 UTC for 08:15 alert | Evidence time coverage, timezone and search/filter parameters must support the specific conclusion. | Fold into common evidence quality, NOT new Splunk-specific UI. |
| ENK-ELASTIC-01 | Pinned host B filter hides host A | Record effective filters and raw-log corroboration; no offline claim from blank dashboard. | Same evidence-quality module as above; no duplicate feature. |
| ENK-SOAR-01 | Human approved one sandbox message, playbook removed 480 production messages; recap wrong target isolated billing production server | Compare explicit approved environment, resource IDs, count, method and time against actual audit; on mismatch escalate. | No auto-restoration/containment; authorised responder and service owner decide. Technical success is not authorised success. |
| ENK-SOAR-02 | K2 completed once, retry worker queued duplicate after timeout | Check durable operation identity/outcome before retry; handle pending unsafe duplicates separately. | Audit ticket create, mail sending and assessment idempotency separately. Closing a verification check does not clear the retry queue. |

## Scope and delivery order

### Gate A — small, non-destructive operational improvements

1. Complete code-level audit of existing evidence and mail retry paths before creating APIs.
2. Design a **single** evidence review vocabulary reused across EDR/SIEM/SOAR:
   `source_event_id`, exact source/asset, observed time/timezone, scope,
   effective search filters, observed state, verification state, follow-up owner.
3. Make the distinction requested / attempted / executed / verified explicit
   in UI/Work Notes without inventing a production integration. Review mandatory
   evidence only on sensitive incident ticket types; maintain short routine flow.
4. Add regression tests for mismatched target, outdated telemetry, excluded alert
   window, absent human acknowledgement, and pending ambiguous action.
5. CI and Debian headless + native GUI acceptance. Record actual outcomes.

### Gate B — persistence and multi-analyst authority (not an unreviewed quick patch)

1. Duplicate-to-primary durable link, transactional duplicate-only closure,
   strict event/owner/scope check, primary stays OPEN; audit migration.
2. Authenticated principal and team/tenant model; RBAC/ABAC at service boundary,
   denied action events and human receipt/acknowledgement. A profile name or OS
   account by itself is insufficient evidence of multi-user authorization.
3. Versioned approval and execution evidence for sensitive customer actions;
   compare approved targets/environment with actual action results.
4. Approved/vetted workbooks and classification-specific evidence closure gates;
   no automatic promotion of Work Notes to instructions.
5. Event timings/quality metrics derived from authoritative timestamps, including
   separate requested/executed/verified/acknowledged moments.

## Acceptance and safety

- No production PostgreSQL schema/data change without explicit owner approval,
  read-only preflight, migration manifest/checksum verification, tested backup
  and recovery rehearsal.
- Changes must be small, reviewable PRs; no destructive Debian Git commands.
- Tests must distinguish code assertions, GitHub CI, local Debian and native GUI.
- Synthetic training examples must be labelled and must not create production
  incidents, external mail or assessment authorisations.
- User-facing workflows stay lean for a solo operator and scalable for L1–L5.
- At course gate, confirm code delivered, PR and SHA, test results and any
  remaining deployment/migration work; do not mark design as implementation.

**Next code change:** target one approved Gate A evidence/verification contract
after inspecting its exact integration points, then test before merge. Follow
with the more extensive Gate B work under the separate authorisation gates.
