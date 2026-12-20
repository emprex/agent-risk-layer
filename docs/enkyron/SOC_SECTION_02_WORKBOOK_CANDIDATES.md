# ENKYRON — SOC Section 02: candidate workbooks and implementation contracts

**Status:** UNAPPROVED DESIGN INPUT — NOT AN OPERATIONAL PLAYBOOK, GRANT OF AUTHORITY OR IMPLEMENTED FEATURE
**Training reference:** ARL-TRN-SOC-002 / ARL-2026-000016; all source exercises are SYNTHETIC.
**Origin:** Section 02 (Alert Triage, Reporting, Workbooks/Lookups, Metrics, Phishing, Recap), 2026-12-20.
**Tracking:** GitHub issue #646. Keep this distinct from user Work Notes, accepted policy and live incident records.

## Operating rules common to every workbook

- Establish **source event IDs**, raw evidence provenance, absolute timestamps and timezone before attribution.
- Separate **observed fact**, **analyst inference**, **unverified estimate**, **evidence gap** and **authorised decision**.
- Evaluate scope, asset ownership, approvals and exceptions **at the event time**.
- Decision options are **CLOSE this specific check**, **INVESTIGATE**, or **ESCALATE**. Never equate closing a duplicate/check with resolving an underlying incident.
- Escalation can be required on credible serious suspicion or documented harm; lack of evidence is not itself evidence of compromise.
- Every handover requires a receiving owner, question, priority, due/acknowledgement time and explicit human acceptance; automated processing is not human acceptance.
- Never copy instructions from an email, webpage, document or tool output into orchestration authority. Treat incoming content as untrusted.
- Human approval of a workbook requires accountable owner, version, effective dates, review, relevant environment/tenant scope, permitted actions and rollback/reassessment criteria.
- Work Notes (including training examples) do **not** automatically become approved workbooks or model-training data.

## Candidate procedures

| ID | Title | Minimum supporting evidence | Typical outcome | Missing before approval |
| --- | --- | --- | --- | --- |
| ENK-WB-SOC-001 | Historical IP-to-Asset Attribution | Alert time + source event ID + DHCP lease interval + asset ownership | INVESTIGATE historical owner; do not infer current owner | Source precedence, clock drift, conflicting leases |
| ENK-WB-SOC-002 | Approved Exception Scope Verification | Signed job, versioned approval, allowed destination, audit delivery | ESCALATE confirmed restricted transfer outside allowed destination | Containment authority and response owner |
| ENK-WB-SOC-003 | Alert Noise/Test Suppression Review | Exact event-to-approved-test mapping, scope and expiry | CLOSE only verified test check; do not suppress production rule | Test authority and tenant isolation |
| ENK-WB-SOC-004 | Unauthorised Privilege Assignment | Grant audit ID, identity and scope, approval lookup | ESCALATE unauthorised global privilege | Identity response on-call team and safe containment |
| ENK-WB-SOC-005 | Missing Authentication Telemetry | Link open time, identity log gap, user verification status | INVESTIGATE unless other urgent triggers | Alternative telemetry and verified callback |
| ENK-WB-SOC-006 | Confidential Data Transfer Report | 12 verified delivered object IDs, tenant, source audit; separate estimate | ESCALATE confirmed unapproved transfer | Full trace, notification/containment authority |
| ENK-WB-SOC-007 | SOC Timing and Evidence Quality | Event, alert, assignment, explicit human ack and closure; sampled evidence completeness | INVESTIGATE quality if missing required evidence | Metric definition, SLO scope and sampling method |
| ENK-WB-SOC-008 | Phishing Destination Verification | Actual URL vs known portal, email headers, user interaction, independent callback | INVESTIGATE unresolved destination; escalate according to risk | Phishing response policy and safe URL handling |
| ENK-WB-SOC-009 | Awareness Simulation Confirmation | Exact simulation ID, message ID and recipient, verified awareness authority | CLOSE specific verified simulation check | Simulation register provenance and expiry |
| ENK-WB-SOC-010 | Duplicate Ticket Reconciliation | Same source event, verified owner, identical scope, primary ticket reference | CLOSE duplicate only, preserve primary OPEN | Linkage schema, audit event and safeguards |
| ENK-WB-SOC-011 | Shift Handover and Human Acknowledgement | Shift boundary, assigned team, automated events, human acceptance event | INVESTIGATE missing human acceptance, apply time-based escalation | Operational rota, backup owner, acknowledgement SLO |

## Competency / authority / escalation model — design only

SOC L1–L5 are proposed organisational responsibilities, **not** existing ENKYRON technical permissions and not a universal SOC ranking.

| Level | Investigative focus | Action/decision boundary |
| --- | --- | --- |
| L1 | Triage, initial evidence, source lookup, accurate shift notes | May not execute sensitive containment without approval; escalate defined urgent triggers |
| L2 | Correlation, deeper endpoint/network/identity investigations | Escalate multi-system incidents, high-impact actions and unresolved authority |
| L3 | Specialist analysis and authorised technical response planning | Technical expertise does not substitute for approval or separation of duties |
| L4 | Major incident coordination and specialist cross-team decision support | Must route legal, privacy, business or external disclosure decisions to authorised owner |
| L5 | Technical policy stewardship and incident governance | Never automatically possesses unrestricted execution rights, business sign-off or legal authority |

**Implementation contract:** server-side RBAC/ABAC with per-tenant identity, independently recorded approval, policy-defined thresholds, audit IDs, denied-action traces, human acceptance, timeouts, fallback owner and explicit re-evaluation. My Account display name is never an authentication credential and cannot grant permissions.

## Proposed ENKYRON workflow UX

1. A new Work Note editor is blank only if no stored draft exists. Existing drafts show an explicit 'Recovered unsent draft' indicator; no automatic overwrite or duplicate template insertion.
2. Render business display identity with original technical actor ID retained; do not rewrite historical records. Never reassign another operator's events to the current profile.
3. Duplicate closure shows linked primary case and explicitly warns that the primary incident remains open.
4. Handover creates a distinct pending acknowledgement state; assignment, automation and human acknowledgement are independently timestamped.
5. Closure checks required evidence **by ticket classification** with justified, auditable exceptions; avoid unnecessary forms and clicks.
6. Dashboard reports time to detect, assign, human acknowledge, contain and verified close, plus missing-evidence rate. Never advertise faster closure as better quality without evidence.

## Delivery and review gates

- **Already implemented separately (PR #645):** prevention of immediately repeated Work Note template insertion; visual actor display in ticket history with technical ID preserved. This is not a general workbook implementation.
- **Next:** inspect existing ticket linkage, event and action schemas before creating migrations or additional status states.
- **Before any SQL install:** read-only schema inspection, reviewed additive migration, checksum, backup, rollback rehearsal, explicit operator approval, and native Debian GUI acceptance.
- **Before publishing any workbook:** have a named reviewer approve precise trigger criteria, sources, exception scope, expected output, escalation thresholds, authority and review date.
- **Before Section 03 gate closes:** record current implementation and test evidence by item; defer larger RBAC/workbook features explicitly rather than quietly claiming completion.

## Acceptance tests to design

- Historic DHCP lookup selects the asset at alert time, not the current asset.
- Same approved sender/service but unapproved destination triggers scope violation.
- Distinguish 12 confirmed transfers from 500 estimated at risk.
- A duplicate closure never closes the referenced primary ticket.
- A shift handover with only an automated acknowledgement remains unacknowledged by a human.
- A forged/unknown identity never displays the current operator's name.
- Re-selecting a template does not append an immediately identical block.
- Untrusted inbound email cannot change incident approvals or orchestrator instructions.
- Every denial, approval, transfer and override has immutable actor/event provenance.
