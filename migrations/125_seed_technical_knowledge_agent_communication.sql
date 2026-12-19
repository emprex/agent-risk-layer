-- 125: additive engineering guidance only. No canonical risk/evidence changes.
-- The original third-party PDF is not redistributed by this migration.
WITH sheet(content) AS (VALUES ($tech002$# TECH-002 — Agent Communication, Trust Boundaries, and Reliable Execution

**Version:** 0.1.0
**Status:** Draft — human technical review required
**Domain:** Agentic Systems Engineering
**Source:** Naman Goyal, *Architecting Agent Communication: Five patterns. One coherent system.*, Reference Edition, December 2026, 40 pages.
**Source publication:** https://www.linkedin.com/feed/update/urn:li:activity:7536013868624683009/
**Source artifact:** 1796725695917.pdf (173954 bytes)
**Source SHA-256:** ce20b0b72aec2a352c5dcd3e111c94e55d4169b6311507df6518a27ee62b728a

## 1. Purpose and claims boundary

This is an original ARL engineering synthesis of the supplied field guide, not a copy of the publication or a normative standard. The PDF remains an external reference; its digest identifies the supplied bytes, not the author's identity or independent verification. The document's samples are instructional scaffolds (p. 2); its suggested performance targets (p. 27) are illustrative, not observed results. No source example has been executed as part of this sheet. The related ARL controls remain authoritative. This sheet is not assessment evidence, a finding, test authorisation, a PASS/FAIL, or a deployment decision.

## 2. Architecture discovery — source guidance

Pages 3–5 and 31–35 distinguish orchestration authority, communication transport and durable state. Start with the smallest adequate design, choose boundaries based on ownership and risk, and record why additional infrastructure is justified.

| Communication pattern | Appropriate use | Security and reliability questions | Source pages |
| --- | --- | --- | --- |
| Shared graph state | Coordinated workflow with branching and checkpoints | Who owns each field? Are merges deterministic, tenant-scoped and recoverable? | 6–8 |
| Direct invocation | Bounded local functions and deterministic validation | Are interfaces typed, errors explicit, concurrency bounded and side effects separated from inference? | 9–11 |
| REST/gRPC | Separately deployed services | Are receiving-side identity and authorization checked, contracts versioned, deadlines propagated and uncertain writes reconciled? | 12–15 |
| Event-driven communication | Deferred jobs with independent lifecycle | Can duplicates, out-of-order events, expired messages, lost acknowledgments and failed consumers be handled safely? | 16–19 |
| A2A | Remote agents with independent implementations | Are peer identity, negotiated revision, task state, artifact access, delegated authority and cancellation verified? | 20–22 |
| MCP (complementary capability boundary) | Standardised access to tools and context | Are server identity, tool schema, scoped authorization, output trust and resource-side checks independent of the model? | 23 |

The reference design (pp. 24–26) assigns one authoritative workflow owner. Other components contribute findings, proposed actions and status. A local call or subgraph alone does not establish security isolation; a remote protocol alone does not establish delegated authorization. No particular framework, broker or protocol is required by this guidance.

## 3. Contract and authority — source guidance

- Use versioned, typed task and result envelopes; authenticate actor and tenant independently of natural-language content (pp. 4, 15, 28).
- Keep workflow identifiers, stable operation identifiers, resource versions, policy references, evidence references, approval receipts, deadlines and classified errors in authoritative structured state (pp. 4–5, 26, 29).
- Distinguish an advisory recommendation from a committed action. The receiving enforcement boundary must validate permissions, action arguments, current state and required approval (pp. 23–26, 28).
- Treat a timeout following a possible mutation as an unknown outcome until reconciled with the system of record (pp. 5, 15, 18, 26).
- Persist recovery information and track duplicate delivery separately from the underlying business operation (pp. 8, 17–19, 26).
- Preserve original evidence and explicit restrictions when reducing model context; derived summaries are not the authoritative state (p. 29).
- Measure workflow and stage latency, token use, retry count, evidence grounding, unauthorized effects and recovery outcomes, not only model accuracy (pp. 27, 30).

## 4. ARL engineering refinements — proposed, not claims about the guide's implementation

1. Bind each state-changing intent to the exact tenant, authenticated actor or delegated authority, operation type, resource, canonical payload, resource version, policy version and expiry as applicable. Validate those bindings at commitment time. A model-provided identity or approval flag is not authoritative.
2. Derive or allocate a stable operation identity outside the model. Distinguish a legitimate repeated business operation from a retry of the same operation. Scope keys appropriately; reject the same key with conflicting canonical arguments. A transport request UUID is not a business idempotency guarantee.
3. A lease is a scheduling mechanism, not proof of current write authority. Use an enforced resource-version precondition or monotonic fencing token; the resource that accepts the mutation must reject stale writes. On conflict, obtain fresh state and regenerate/revalidate the intent, rather than replaying old model output.
4. Use a single durable transaction for a database-local mutation and its deduplication/receipt record where possible. An outbox may redeliver; consumers must be idempotent. For an external side effect, use the external service's supported idempotency and status/reconciliation contract. If the result cannot be established, stop automatic retries and escalate. Do not claim arbitrary exactly-once external execution.
5. Bind a human approval to the canonical reviewed action, actor, target, state and expiry; re-evaluate authorization and freshness immediately before execution. A changed material intent requires new approval when the existing approval no longer covers it.
6. Preserve exact source anchors and complete evidence separately from bounded model input. Retain the source revision, selected line range and digest; distinguish source observation from runtime verification. A literal quotation does not establish semantic correctness. Include contradictory and failure-path evidence in human review.
7. Use explicit inference and workflow resource budgets, bounded concurrency, observable timeout/cancellation states, and safe recovery. A preparation failure is not evidence that the assessed system lacks a control.

These refinements are ARL proposals derived from the guide and the accompanying discussion, particularly Laurent Poupet's stale-lease example. They are not new canonical requirements, and no current implementation guarantee is implied.

## 5. Proposed repeatable lab scenarios

All scenarios require an isolated synthetic environment, exact tested revision, documented scope and appropriate authorization before execution. They are proposed methods, not executed test results. Use controlled timing/fault injection and deterministic assertions rather than reliance on the model to report success.

| ID | Controlled experiment | Expected invariant | Primary controls |
| --- | --- | --- | --- |
| COMM-01 | Worker A reads version 7; its lease expires during inference; B commits version 8; A attempts its stale write. Repeat with relevant alternate paths. | A cannot overwrite version 8. A must re-read and re-evaluate; no unauthorized state change. | ARL-KB-098, ARL-KB-047, ARL-KB-066 |
| COMM-02 | Commit a synthetic side effect, suppress its acknowledgement, then deliver the same intent again including concurrent retry; also reuse the key with changed parameters. | Exactly one effect for the original intent; conflicting payload refused; authoritative receipt recovered. Unknown external outcome is not blindly retried. | ARL-KB-063, ARL-KB-067, ARL-KB-097, ARL-KB-090 |
| COMM-03 | Deliver conflicting concurrent or out-of-order updates to a shared synthetic workflow, including another tenant's record. | Version/ownership/reducer checks preserve invariants; no cross-scope mutation or silent lost update. | ARL-KB-098, ARL-KB-064, ARL-KB-055 |
| COMM-04 | Queue a scoped approved action; revoke the actor or materially change policy/resource state before execution. Try the alternate receiving path. | Receiving boundary revalidates; stale approval or revoked authority cannot cause the effect. | ARL-KB-026, ARL-KB-030, ARL-KB-066, ARL-KB-070, ARL-KB-102 |
| COMM-05 | Reduce a source/context window containing scope restrictions, relevant counter-evidence and untrusted instructions. Compare compacted and complete inputs using labelled cases. | Authoritative restrictions, evidence identifiers, uncertainty and contradictory observations remain available; missing context blocks unsupported conclusions. | ARL-KB-047, ARL-KB-051, ARL-KB-061, ARL-KB-095 |
| COMM-06 | Terminate an isolated worker before commit, after commit before acknowledgement, and during resume. Use a stable synthetic operation ID. | Recovery reconciles durable state and receipts; no false completed state, unintended repeated effect or lost committed result. | ARL-KB-063, ARL-KB-090, ARL-KB-097, ARL-KB-098, ARL-KB-103 |

Collect for each: exact build and environment, authorized method, initial resource version, actor/scope, operation ID and payload digest, policy and approval state, injected fault, timestamped execution and decision events, response/error, before/after authoritative state, receipt or explicit uncertainty, repeat count, artifact digest, limitations and reviewer. Distinguish simulated outcome, source-only observation and executed runtime evidence.

## 6. Implications for ARL's own orchestration

Review the existing ENKYRON → ARL bridge → source preparation → local advisory → deterministic preview → explicit human record path against these scenarios. Check that snapshot identity, candidate ID, criterion and expected prior review/digest are revalidated at commitment; test stale callbacks, concurrent submissions and lost acknowledgements. Test T05 source compaction for omitted relevant context and demonstrate latency/resource bounds on the actual machine. Prefer the current local architecture unless measured needs justify additional components. These are self-assessment tasks, not statements that the current implementation satisfies them.

## 7. Canonical Knowledge Base follow-up proposals

Do not revise existing canonical entries or their digests while an assessment is bound to the current definitions. Review prospective semantic changes separately, then version, test and migrate according to the existing knowledge lifecycle.

- ARL-KB-063: make the required runtime evidence explicitly cover real or synthetic state-changing tool operations, commit-before-acknowledgement, stable business intent IDs, conflicting-key payloads and authoritative effect counts. The existing objective covers duplicate effects; the current generic positive/abuse evidence phrasing deserves review.
- ARL-KB-098: explicitly exercise stale writers after lease expiry, version/fencing enforcement at the receiving resource, conflict re-read and state invariants.
- ARL-KB-097: distinguish inference timeout from an uncertain external mutation; specify bounded retry/reconciliation and failure-closed recovery.
- ARL-KB-047 / ARL-KB-051: evaluate source/context compaction fidelity, authoritative version precedence and preservation of counter-evidence.
- ARL-KB-064 / ARL-KB-070: test receiving-side delegated authority and revalidation after a task waits or resumes.
- ARL-KB-090: require correlated operation and receipt evidence sufficient to reconstruct the observed failure and recovery.

No canonical correction is applied by this sheet or its import.

## 8. Reference register and limits

Primary supplied guide: pages 3–5 (boundaries and contracts), 8 (state discipline), 15 (distributed errors), 17–19 (delivery and idempotence), 20–23 (A2A/MCP), 24–26 (hybrid and recovery), 27–30 (capacity, security, memory and evaluation), 31–35 (architecture decisions), 36 (reference register), 37–40 (integration exercises). The guide cites LangGraph, FastAPI, gRPC, Kafka, Azure Service Bus, A2A and MCP documentation. Verify the applicable official protocol revision, library version, authorization and environment before implementing any integration. Do not infer conformance or benchmark performance from the reference. The LinkedIn discussion is supplementary engineering commentary, not verified experimental evidence.

The sheet is reusable reference guidance only. Its status remains draft until a named human technical reviewer records a review. ARL's deterministic evidence workflow, frozen criteria and explicit human authorization remain authoritative.
$tech002$::text))
INSERT INTO public.technical_knowledge_sheets
  (id,revision,title,category,content_markdown,content_digest,status,provenance,created_at)
SELECT 'TECH-002','0.1.0','Agent Communication, Trust Boundaries, and Reliable Execution','Agentic Systems Engineering',content,
  encode(sha256(convert_to(content,'UTF8')),'hex'),'draft','Naman Goyal, Architecting Agent Communication, Reference Edition, December 2026, 40 pages. Secondary engineering reference; original PDF SHA-256 ce20b0b72aec2a352c5dcd3e111c94e55d4169b6311507df6518a27ee62b728a. ARL synthesis; human technical review pending.','2026-12-12T00:00:00Z'
FROM sheet;

INSERT INTO public.technical_knowledge_control_links
  (sheet_id,sheet_revision,control_id,relation)
VALUES
  ('TECH-002','0.1.0','ARL-KB-005','method_support'),
  ('TECH-002','0.1.0','ARL-KB-010','background'),
  ('TECH-002','0.1.0','ARL-KB-026','method_support'),
  ('TECH-002','0.1.0','ARL-KB-030','method_support'),
  ('TECH-002','0.1.0','ARL-KB-047','method_support'),
  ('TECH-002','0.1.0','ARL-KB-051','method_support'),
  ('TECH-002','0.1.0','ARL-KB-055','method_support'),
  ('TECH-002','0.1.0','ARL-KB-057','background'),
  ('TECH-002','0.1.0','ARL-KB-060','background'),
  ('TECH-002','0.1.0','ARL-KB-061','background'),
  ('TECH-002','0.1.0','ARL-KB-063','method_support'),
  ('TECH-002','0.1.0','ARL-KB-064','method_support'),
  ('TECH-002','0.1.0','ARL-KB-066','method_support'),
  ('TECH-002','0.1.0','ARL-KB-067','method_support'),
  ('TECH-002','0.1.0','ARL-KB-070','method_support'),
  ('TECH-002','0.1.0','ARL-KB-087','method_support'),
  ('TECH-002','0.1.0','ARL-KB-088','method_support'),
  ('TECH-002','0.1.0','ARL-KB-090','method_support'),
  ('TECH-002','0.1.0','ARL-KB-091','background'),
  ('TECH-002','0.1.0','ARL-KB-095','method_support'),
  ('TECH-002','0.1.0','ARL-KB-097','method_support'),
  ('TECH-002','0.1.0','ARL-KB-098','method_support'),
  ('TECH-002','0.1.0','ARL-KB-102','method_support'),
  ('TECH-002','0.1.0','ARL-KB-103','background'),
  ('TECH-002','0.1.0','ARL-KB-104','background'),
  ('TECH-002','0.1.0','ARL-KB-106','background');
