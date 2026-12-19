# ARL Guardian Bloc B — SEC-02 Security Boundaries / SEC-03 MCP Permissions

## Purpose
This is an **evidence-first, read-only review preparation** stage following
SEC-01's SHA-bound static action inventory. It is NOT a claim that the
assessed agent has been penetrated, protected, authorised, or dynamically
tested. The LLM remains outside the security authority chain.

Command (only on an explicitly authorised, clean, local Git repository):

```bash
npm run guardian:bloc-b -- /absolute/path/to/authorised-clean-git-repository > /private/review.json
```

The command uses the **same bounded Guardian source scan** used for the
action inventory. It freezes Git revision and clean state before and after,
does not launch the agent or an MCP server and does not issue network calls.
Outputs are review-only JSON with source references and limitations.

## SEC-02 — Security boundary review

`boundary_review` groups SEC-01 action candidates into:
filesystem, process, network, MCP, database, credentials, communication,
and financial boundaries. For each family it provides:
- number and bounded sample of candidate action IDs;
- required control-evidence topics;
- a synthetic lab scenario that could independently test enforcement;
- prerequisites: written scope, exact source/runtime identity, policy version,
  action/argument digest, observed effect, integrity-bound receipt and human review.

Every family remains `UNKNOWN` / `NOT_TESTED`. Synthetic test scenarios are
**not executed** and the report does not grant permission to execute them.
Cross-cutting scenarios cover fail-closed behavior, exact-approval binding,
and non-instrumented paths. No conclusive PASS/FAIL or severity is asserted.

To actually verify a boundary, a separately authorised staging Rules of
Engagement and independent observed runtime evidence are necessary. That
dynamic-authorisation and runtime-evidence gate is **not completed** by
producing this plan.

## SEC-03 — MCP permission review matrix

Guardian scans supported MCP configuration files within its original
safe-reading loop. Supported naming patterns include `mcp.json`,
`mcp_servers.json`, `.mcp.json`, `mcp-config.json` and
`claude_desktop_config.json`. JSON configs with
`mcpServers`, `servers`, or `mcp.servers` maps are understood.
Unsupported YAML/JSONC, invalid JSON, unrecognised structures and exceeded
limits are reported as explicit partial coverage.

Per server declaration, the matrix records a SHA-256-derived pseudonymous
server ID, file content SHA-256, declared transport class, boolean flags for
local command/remote endpoint, declared tool allowlist size/wildcards,
declared scopes, approval declaration, and counts of environment variables.

Privacy boundary: **no raw server names, tool names, commands, arguments,
URLs, environment key names or environment values** are copied into the
matrix. File paths and digests remain private evidence metadata and should
not be posted publicly without review. Source content is never exported.

A wildcard or a missing approval declaration is a **question for review**,
not proof that actual enforcement is absent. No MCP transport is connected
to; the actual runtime tools, identities and permissions must be separately
observed and verified on an authorised test target.

## Boundedness and integrity
The SEC-01 action profile uses up to 8,000 observations, 2 MB/file and
32 MB source total; the ordinary Guardian commands retain their default
limits. MCP configuration parsing is limited to 32 files per scan and
128 server records per configuration. All overflow, unrecognised config
formats, read errors, excluded files and source-scan truncation must be
reviewed before claiming sufficient coverage.

Git HEAD and clean-worktree checks bind the scan to one Git revision.
This cannot eliminate transient races or prove a deployed runtime was
built from the source. Static source digests bind only file bytes.

## Acceptance
1. `npm run check && npm run lint`
2. `npm run test:guardian`
3. `node --test tests/security-boundary-review-plan.test.js tests/mcp-permission-review.test.js tests/guardian-frozen-action-coverage.test.js`
4. `npm test`, scenario and detection regression in CI, Postgres integration
5. Local Debian run on a clean detached test worktree
6. Human review of diff and scope limitations before merge

**No new branch** is needed. Existing PR #642 is reused; do not
merge or change the public Guardian RC6 artefact until reviewed.
