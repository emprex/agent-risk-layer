# ENKYRON Mail L04 - structured composer validation

Date: 2026-12-18.
Branch: `fix/enkyron-guided-assessment-627-20261208`.
Baseline: `47b176ad179779c7d1fe401e832105b382b8d21b`.
Integrated application commit: `ae4086909cfbcf3b9d6a0dffa21ace264a74337b`.
Status: structured editor implemented, integrated and automatically tested;
human Debian acceptance and real provider delivery are NOT TESTED.
This record does not close every requirement in the broader L04 handover.

## Delivered scope

The existing MailComposer, local draft sidecar and send-review/payload contracts
are reused. No schema migration, account change, application permission change,
merge to main or external mail submission was performed.

Native editable tables support row/column insertion and deletion, table
deletion, undo/redo, multiline Unicode cells, inline images and finite text
styles. The serialized table must reproduce the saved draft text exactly.
The sender generates HTML from validated presentation records, not arbitrary
editor HTML/CSS. A readable text alternative is retained.

Named HTTPS links have distinct display text, Ctrl+K insertion/editing and
context-menu editing/removal. Their destination is exposed in the text
alternative and covered by the reviewed payload fingerprint. Existing sender,
To/CC/BCC and recipient-policy checks are retained.

Rich paste preserves supported styles, tables and links after sanitization
before Qt parsing. Scripts, event handlers and remote resources are excluded.
Unsupported layouts fall back to the full available plain text.

Draft restoration validates a staged document before changing the real editor.
A revision/digest mismatch prevents application of stale formatting; the user
must reopen the correct revision or explicitly choose plain-text recovery.
Signature insertion uses native document positions after tables. Clearing
formatting preserves inline images; spelling marks remain visual only.

The integration also corrects a reproduced Qt 6.10.1 compatibility defect:
QVariant can return an existing two-string conversation identity as a list.
Identity reads in MailThreadList, MailInboxView and ConversationActions are
normalized without relaxing mailbox, UUID, folder or state checks. Negative
tests still reject invalid mailboxes, IDs and protected drag sources.
The incoming HTML reader sanitizer itself is unchanged.

## Executed validation and provenance

Successful integration workflow:
`https://github.com/emprex/agent-risk-layer/actions/runs/50342590468`.
Source commit: `b17e09afbcf310cb21310eccfca42f1c316270c4`.
Verification job: `155298789106` - SUCCESS.
Publication job: `155299123439` - SUCCESS.

The workflow applied the blob-SHA-guarded integration patch, tested it in an
isolated read-only verification job, and published the same deterministic patch
as `ae4086909cfbcf3b9d6a0dffa21ace264a74337b`, after verifying the branch had not
moved. No force push was used. The temporary patch script and write-enabled
publisher workflow removed themselves in that commit. The retained
`enkyron-mail-l04.yml` workflow has contents: read permission only.

Environment: GitHub-hosted Ubuntu 26.04.1, Node 24.21.0,
PySide6_Essentials/Qt 6.10.1, QT_QPA_PLATFORM=offscreen. This is not a Debian
human acceptance test.

| Executed suite | Result |
| --- | --- |
| Professional payload compatibility and structured presentation | 26 PASS |
| Pure Python format validation and clipboard sanitization | 16 PASS |
| Native shared composer and draft roundtrip | 18 PASS |
| Public signature insertion after native tables | 1 PASS |
| Existing HTML reader and folder UX, including QVariant guard | 11 PASS |
| Total | 72 PASS, 0 FAIL |
| JavaScript syntax, Python compilation, git diff --check | PASS |

The native tests include Qt document -> JSON presentation -> Node HTML
renderer -> Qt preview, table/link/image restoration, revision conflicts,
undo/redo, explicit recovery, limits, and read-only/plain-text safeguards.
An offscreen clipboard/deferred-deletion test shutdown fault was corrected;
passing assertions alone were not accepted until the process exited cleanly.

The documentation publication triggers the retained read-only workflow on the
already integrated application. Its result must be checked separately; this
record's 72-test evidence is the successful integration run identified above.

## Reproduction

Run in an isolated test environment, not against live business data:

```sh
node --check desktop/enkyron-mail-formatting.mjs
node --check desktop/enkyron-mail-professional-payload.mjs
node --test tests/enkyron-mail-professional-payload.test.js tests/enkyron-mail-structured-formatting.test.mjs
python3 -B -m unittest discover -s tests -p 'test_enkyron_mail_format.py' -v
QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests -p 'qt_enkyron_mail_structured.py' -v
QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests -p 'qt_enkyron_mail_signature_cursor.py' -v
QT_QPA_PLATFORM=offscreen python3 -B -m unittest desktop.test_enkyron_mail_html desktop.test_enkyron_mail_ux -v
```

## Deliberate bounds and remaining acceptance

Eight tables per message; 20 rows and eight columns per table; 400 cells total.
No nested tables or merged cells. The existing 300-formatting-record/four-image
budgets are global, including cells. Message text is bounded to 20,000 UTF-16
units. Named-link text alternatives are separately bounded to 100,000 units.
Signatures support text/images/named links; tables are message-body features,
not signature-template features. Formatting remains a local, revision-bound
sidecar: this is not cross-device synchronization or a database migration.

NOT TESTED: human Debian acceptance; actual external delivery and rendering in
the recipient's client; a complete production autosave/crash-recovery journey
covering recipients and attached files. No real email was sent.
The dedicated attachment-drop-zone and multi-file inline-reply consistency
requirements from the broader L04 handover are not declared completed by this
structured-editor delivery. Earlier spelling features are preserved; the new
suite verifies that their marks do not alter serialized content, not every
Hunspell lifecycle scenario.

## Debian acceptance procedure, not yet performed

Insert/edit a table, add/remove rows/columns and undo/redo. Add named links and
PNG images inside/outside cells. Save, close and reopen. Verify recipients,
files, signature, text, geometry, links and images; repeat for inline replies
and local recovery. Exercise revision mismatch and cancel plain-text recovery.
Inspect the exact send preview and text alternative. Check conversation drag
and folder selection. A real outbound test requires explicit operator approval;
CI grants no permission to send.
