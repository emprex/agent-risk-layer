# ARL Guardian

Local, read-only capability discovery for AI-agent repositories.

**Author / Founder:** Guillaume Strohecker  
**Project:** AgentRiskLayer (AGENTRISKLAYER LTD)

Guardian discovers capability indicators such as MCP integration, outbound network access,
filesystem mutation, process execution, credential references, and approval/boundary controls.
It organises evidence for human review without assigning findings, severity, control
applicability, or deployment readiness.

## Requirements

- Node.js 22.5 or later
- A local repository or source directory to inspect

Guardian requires no database, no LLM, no Ollama, no API key, and no hosted ARL service.

## Commands

```bash
arl-guardian --version
arl-guardian --help
arl-guardian inspect .
arl-guardian inspect . --json
arl-guardian report .
arl-guardian evidence .
```

- `inspect` gives the detailed local console view.
- `report` gives a concise customer-facing Markdown report.
- `evidence` gives the separate technical evidence appendix.

## Authority boundary

Guardian is observational decision support only. All matches and MCP correlations are unverified static text indicators, not proof of
agent authority. Automatic candidate architecture facts are disabled in this preview. Guardian does not determine findings, severity, control applicability,
or deployment readiness. Human ARL review is required for authoritative assessment decisions.

## Privacy and execution model

- read-only source traversal; no target code execution, Git commands, Git helpers, or target dependency installation
- no outbound network calls by Guardian
- symlinks, hardlinked files, special files, and different-device entries are excluded within the selected source tree
- a single bounded source scan feeds both detectors and MCP correlation; scope reports omissions and truncation
- Git revision, when available, is passive, unverified metadata read inside a real local `.git` directory; working-tree cleanliness is always unknown
- credential-like environment variable names may be reported; raw source lines and environment values are not intentionally emitted. Review file paths and reports before sharing.

Use a stable local checkout or read-only snapshot, with least-privilege permissions and no network mounts. Guardian is not a filesystem sandbox and does not guarantee confinement against concurrent hostile filesystem mutations, bind mounts, or a compromised host. Filesystem access may update OS access times. RC6 requires non-following and non-blocking file-open support; regression tests were run on Linux / Node.js 22. Windows support is not established.

Default limits: 15,000 source files, 1,000,000 bytes per file, 24,000,000 source bytes, 1,000 observations (including derived correlations), 100,000 directory entries, 64 directory levels, 16,384 characters per inspected line. Passive Git metadata has a separate small read budget. Exclusions, unreadable files, oversized lines and limits reduce coverage. An empty or truncated scan does not establish absence of capabilities. Detectors remain heuristic, not an AST, data-flow, or runtime analysis.

To run regression tests from an unpacked package: `npm test`.

## Package boundary

This standalone package intentionally contains only Guardian discovery, reporting, and the
small public ARL handoff contract. The private ARL control engine, assessment state, findings,
severity logic, runtime testing, persistence, and readiness logic are not included.

This is a public-preview pre-release package (0.3.0-rc.6). Copyright AGENTRISKLAYER LTD. All rights reserved.
