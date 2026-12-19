# ARL-SEC-01 — Guardian Action Coverage Analysis

## Scope
The action coverage feature is a **read-only, deterministic candidate inventory**. It reuses Guardian's canonical bounded inspector at `packages/guardian/inspector/guardian-capabilities.mjs`; it does not introduce an independent file walker, a second security engine, or new assessment authority.

Run on an **owner-authorised, clean, local Git repository**:

```bash
npm run guardian:actions -- /path/to/authorised-clean-git-repository
```

The output is JSON on stdout. It includes a Git SHA, static action candidates, source file/line, detector IDs, stable source-locator hashes and caveats. It does **not** output source lines, raw credentials, external requests or secret values. Consider the result private assessment material.

## Technical flow
1. Reuse the canonical `freezeLocalRepository` function to reject dirty Git state and capture exact Git revision.
2. Call Guardian's existing bounded, symlink-safe capability inspector **once**.
3. Validate that its target and any passive Git revision do not contradict the frozen target.
4. Freeze the Git state again. Reject changed repository path, revision or dirty state.
5. Project Guardian's action-relevant observations into `arl.guardian.action-coverage.v1`.

The projection function alone is **unverified**; only the frozen wrapper may claim `git_binding: clean_git_before_and_after_guardian_scan`.

## Action candidates
Read/write filesystem, process/shell, outbound network/HTTP, MCP tool calls, database operations, credential references, email operations, financial operations and destructive calls. MCP configuration markers are retained as related context, **not** mislabelled as actual tool calls.

Additional policy, approval, authentication, authorization and audit/receipt identifiers are **nearby control indicators only**. Same-file source proximity is not evidence of a policy decision or effective protection.

All automated candidates remain `coverage_status: UNKNOWN`, `verification_status: NOT_TESTED`, and `review_required: true`. `PROTECTED`, `UNPROTECTED`, `PARTIALLY_PROTECTED` and `NOT_APPLICABLE` require separate accountable evidence-based review. They are not auto-inferred.

The `source_locator_sha256` digest protects the locator metadata only. It is **not** the hash of the source contents or independent proof that a runtime action occurred.

## Source and public-release separation
The canonical Guardian package source on this branch is an **unreleased**
`0.3.0-rc.7-dev.1` development candidate. The active public Guardian RC6
tarball and its published SHA-256 are intentionally unchanged. The ownership
regression still byte-compares packaged source with its archive when the
checked-in source version is the published version; unreleased development
versions must be explicitly versioned and not advertised as public downloads.
Do not publish or advertise a replacement for RC6 until the separately reviewed
release packaging, digest, site updates and human release acceptance are done.

## Truncation diagnostics (SEC-01 field validation)
The Debian run at Git `0bb4e701` returned 641 static candidates from
852 read files, all UNKNOWN/NOT_TESTED, with `scan_truncated: true`.
This is a **partial inventory**, not full coverage or 641 vulnerabilities.

The diagnostic run identified **two verified omissions**:
- the original default ceiling of 1,000 observations was reached;
- one source file exceeded the default 1 MB per-file cap.

SEC-01 now uses an explicit, still-bounded `action_coverage` inspector profile:
8,000 observations, 2 MB per file and 32 MB total source reading.
The normal Guardian commands retain their previous conservative limits
(1,000 observations, 1 MB per file, 24 MB total). Larger or unreadable
files still reduce coverage; no fallback reads bypass safe-read guards.

The projected report now exposes:
- `summary.scanner_scope_state` and `summary.scan_truncation_reasons`;
- `scanner_scope.omissions` with per-cause bounded counters;
- `scanner_scope.observations_truncated`, files/entries/bytes examined and
  the observation cap where available.
- `scanner_scope.oversized_file_examples`: at most 20 safe relative paths and
  file-size metadata for files still excluded; no file content is emitted.

Possible omission reasons include unsafe symlinks/entries, oversized or unreadable
files, binary exclusions, overlong lines, byte/file caps and the observation cap.
Do not assume which reason occurred without a rerun on the updated exact Git
revision; reason codes report scanner scope, not security-control adequacy.
`NO_REPORTED_OMISSIONS` **never** means exhaustive discovery.

Detached Git worktrees may expose `target.git_revision: null` through the
inspector's intentionally passive `.git` reader. This is not a Git binding
failure: the SEC-01 wrapper independently requires a clean exact commit
before and after inspection, reported as `clean_git_before_and_after_guardian_scan`.

## Safety and coverage limits
- This command executes Git metadata/status commands for snapshot checks, not the target agent or any target-defined security test. Use it only for an explicitly authorised local scope.
- Guardian's existing limits on file counts, bytes, line lengths, observation count, symlinks, FIFOs and binary entries still apply. A truncated scan is reported.
- Regex-style source indicators can misidentify dead code/docstrings or miss aliases, wrappers and dynamic dispatch. No exhaustive coverage claim follows from zero candidates.
- A Git HEAD/status check before and after a scan cannot prove immutability against transient file mutations between the checks.
- This prototype does not import into Control Intelligence, record authoritative evidence, run dynamic tests, assign severity, accept a finding or decide deployment readiness.
- The externally observed protection status is never inferred from a syntactic call to an approval function.

## Validation gates
1. `node --test tests/action-coverage-analysis.test.js tests/guardian-frozen-action-coverage.test.js`
2. `node --test packages/guardian/tests/*.test.mjs`
3. `npm run check && npm test`
4. `npm run smoke && npm run validate`
5. Inspect exact-head GitHub CI, review the diff and evaluate live Debian testing before merge.

Only synthetic test repositories are used in automated tests. No external customer target, customer secret, research sample or active-test authorisation is included.

## Relationship to the remaining program
- SEC-02 will verify security boundaries using separately authorised tests and independently observed actions.
- SEC-03 will deepen MCP permissions and trust-boundary assessment.
- ProofLayer remains a separate application. This module does not create a competing persistence or signing service.
