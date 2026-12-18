# ENKYRON Mail L04 - structured composer validation

Date: 2026-12-18. Branch: `fix/enkyron-guided-assessment-627-20261208`.
Baseline: `47b176ad179779c7d1fe401e832105b382b8d21b`.

## Scope

The existing MailComposer, draft sidecar, reply recovery, send review and
provider payload are reused. No schema migration, account change, application
permission change, merge to main or external mail submission.

The presentation array accepts explicit HTTPS link runs and rectangular table
runs alongside existing numeric styles and PNG runs. Table metadata must
reproduce the saved draft text exactly. The sender generates HTML from finite
rules, not editor HTML/CSS. Named link destinations appear in the text
alternative and are covered by the exact review fingerprint.

The native integration adds editable cells, row/column insertion/deletion,
undo/redo, named links and sanitized rich paste. Restoration validates a staged
document before changing the real editor. A revision/digest mismatch requires
the correct original revision or an explicit plain-text recovery decision.
The existing inbound reader sanitizer is unchanged.

## Deliberate bounds

Eight tables per message; 20 rows and eight columns per table; 400 cells total.
No nested tables or merged cells. Existing 300-formatting-record/four-image
budgets are global, including cells. Message text remains bounded to 20,000
UTF-16 units. Signatures keep text/images/named links; tables are message-body
features, not signature-template features. Formatting remains a local,
revision-bound sidecar, not a new database or cross-device synchronization.
Unsupported clipboard layouts fall back to the full available plain text.

## Executed and pending validation

Local executed before publication: 20 new Node tests PASS, 16 pure Python tests
PASS; Python syntax checks PASS. Qt results are pending the isolated workflow
and must not be inferred from these counts. The temporary integration workflow
applies a blob-SHA-guarded patch, tests it without write credentials, and only
then publishes that exact patch on the existing branch with a fast-forward
check. The one-use publisher/script remove themselves; ongoing L04 regression
checks use contents: read only.

```sh
node --test tests/enkyron-mail-professional-payload.test.js tests/enkyron-mail-structured-formatting.test.mjs
python3 -B -m unittest discover -s tests -p 'test_enkyron_mail_format.py' -v
QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests -p 'qt_enkyron_mail_structured.py' -v
QT_QPA_PLATFORM=offscreen python3 -B -m unittest desktop.test_enkyron_mail_html desktop.test_enkyron_mail_ux -v
```

Real provider delivery and human Debian acceptance remain NOT TESTED. No
external test message is sent. The verified publication and CI outcome must be
recorded before declaring integration complete.

## Debian acceptance, not yet performed

Insert/edit a table, add/remove rows/columns and undo/redo. Add named links and
PNG images inside/outside cells. Save, close and reopen. Verify recipients,
files, signature, text, geometry, links and images; repeat for inline replies
and local recovery. Inspect the exact send preview and text alternative.
Sending a real message requires explicit operator approval; CI grants none.
