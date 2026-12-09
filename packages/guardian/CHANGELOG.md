# ARL Guardian changelog

## 0.3.0-rc.6 — security hardening preview

- Removed all Git subprocesses. Revision is passive, unverified local metadata; working-tree cleanliness is always unknown.
- Static text matches and MCP chain correlations are indicators only. Automatic candidate architecture facts are disabled; the public handoff schema and allowlist are retained.
- One bounded source scan feeds both raw detectors and MCP correlation. All observations share the same cap and omitted evidence is reported.
- Bounded regular-file reads, non-following opens, parent-directory checks, hardlink and special-file exclusion, and explicit incomplete-scope reporting.
- Added simple Python subprocess import and open-for-writing indicators; no AST or runtime analysis is claimed.
- Added CLI help/version, consistent package version, and regression tests.

## 0.3.0-rc.5

Superseded preview. Do not use it to inspect untrusted repositories: its Git status invocation may execute target-configured Git helpers and its textual evidence was too strong.
