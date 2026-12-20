# ENK-TICKET — Restricted 126–128 release procedure

**Status:** Draft; not an approval to migrate the live operator database.
**Source:** PR #644, feature branch `feat/enk-ticket-01-categories-triage-20261220`.

## Scope and invariants

- Only migrations `126_enkyron_ticket_categories.sql`, `127_enkyron_ticket_archive_restore.sql`, and `128_enkyron_work_note_drafts.sql` may be installed.
- No use of `src/migrations.js` or the general ARL migration runner: it scans all pending migrations.
- PostgreSQL `arl_local` on local socket port 5432, authenticated as the real Debian OS operator, remains authoritative.
- Historical `021_paid_assessment_remediation_scope.sql` stays absent from the active SQL scan, with its SHA-256 proven against the immutable ledger by the existing forensic audit.
- All ticket, note, review, attachment and event records must survive. Archiving does not delete evidence; Work Note drafts are not official notes or security verdicts.
- No Mail, CRM, PSA, security assessment authority or multi-user RBAC changes.

## Preconditions

1. On Debian 13, stop ENKYRON desktop windows that might edit tickets. Ensure the Git working tree is clean and the current branch is the reviewed ENK-TICKET feature branch.
2. Confirm PostgreSQL 17 and the Debian `pg_virtualenv` utility are installed. **Do not install extra packages automatically** as part of a migration.
3. Confirm code and migration source SHA-256 against reviewed Git commits. No unreviewed changes to migration SQL are permitted.
4. A prior `node scripts/enkyron-ticket-schema-preflight.mjs --check` must report `plan_ready_for_review: true` and no issues. The expected only-pending list is 126, 127, 128. The old 021 source is intentionally missing, but its recorded checksum must match.
5. Verify all CI and offline Qt regressions, plus restore rehearsal, before considering a live deployment. Any failure means **STOP**.

## Read-only compatibility preflight

```bash
cd ~/agent-risk-layer
node scripts/enkyron-ticket-schema-preflight.mjs --check
node scripts/enkyron-ticket-install.mjs --check
```

Both commands are read-only and do not create backup files or change schema.

## Separate full restore and migration rehearsal (NO live schema writes)

```bash
node scripts/enkyron-ticket-install.mjs --rehearse
```

This command:
- Creates a fresh private, owner-only PostgreSQL custom archive of `arl_local` under `~/.local/share/enkyron/backups/` (not encrypted; preserve its confidentiality).
- Checks its archive directory and streaming SHA-256 without loading the entire dump into memory.
- Uses `pg_virtualenv -v 17` on a **forced, non-production port 55477** and verifies temporary-cluster identity and exact archive SHA before restoring anything.
- Restores the full archive to an isolated throw-away PostgreSQL database, verifies the historical migration receipt and existing business row counts, tests 126–128 with an intentional rollback, and then re-tests them as a commit **only in that disposable restored database**.
- Leaves the live database untouched. The temporary PostgreSQL cluster is destroyed on process exit. The private recovery archive is retained.

If the rehearsal fails, **do not run `--apply`**. Preserve the backup and investigate the failed prerequisite without editing production data or migration receipts.

## Controlled live installation (only after rehearsal and UAT approval)

```bash
node scripts/enkyron-ticket-install.mjs --apply
```

This intentionally requires a TTY and the exact confirmation `INSTALL ENK-TICKET 126-128`. It independently repeats the read-only preflight, creates a **fresh** recovery backup, **repeats** the full restore/rollback/commit rehearsal, re-verifies the migration ledger, obtains the same advisory transaction lock used by the canonical migration runner, and applies exactly three reviewed SQL scripts and their SHA-256 receipts **in one transaction**. No action touches production if a guard or rehearsal fails. The database transaction is rolled back if the change or in-transaction verification fails.

**A private custom backup is not an encrypted archive and an archive listing is not a restoration test.** The actual throw-away restore and migration rehearsal are mandatory before the live transaction.

## Post-deployment read-only checks

```bash
psql -X -d arl_local -v ON_ERROR_STOP=1 -c "
SELECT version,applied_at FROM schema_migrations
WHERE version IN (
'126_enkyron_ticket_categories.sql',
'127_enkyron_ticket_archive_restore.sql',
'128_enkyron_work_note_drafts.sql'
) ORDER BY version;"
```

Expect three registered versions with reviewed SHA-256. Inspect ticket/note/event/triage counts against the recorded rehearsal before opening ENKYRON. Run the targeted Node and Qt tests; then perform a human UAT ticket from creation through Work Notes, closure, archive and restore. Measure the acceptance times on a **new routine internal test ticket**, never on a historical security case.

## Recovery policy

- No automatic production restore. Preserve the verified custom archive and report the blocker.
- An authorised operator must independently assess any rollback after a successful schema commit; a full database restore can overwrite new work performed after backup.
- If ENKYRON remains open or another operator is changing ticket records during the backup/release interval, stop and repeat the release preflight.
- Only mark the GitHub PR ready and merge after migration receipts, real GUI UAT, security bypass regressions and user acceptance are recorded.
