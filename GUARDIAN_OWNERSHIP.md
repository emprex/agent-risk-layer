# ARL Guardian canonical ownership

## Role

ARL Guardian is the local, read-only capability-discovery component of AgentRiskLayer. It maps reviewable repository evidence for MCP, outbound network access, filesystem mutation, process execution, credential references and approval boundaries without running the assessed agent.

Guardian produces observations and evidence for human review. It does not decide control applicability, evidence validity, finding severity, finding closure, readiness or deployment.

## Canonical ownership

The canonical owner is the AgentRiskLayer repository:

`emprex/agent-risk-layer`

The current published preview is:

- product version: `0.3.0`
- active release candidate: `0.3.0-rc.6`
- artifact: `public/downloads/agentrisklayer-guardian-0.3.0-rc.6.tgz`
- digest sidecar: `public/downloads/agentrisklayer-guardian-0.3.0-rc.6.tgz.sha256`

Earlier RC artifacts are retained only as historical release evidence and are not active releases.

## Source status

The standalone Guardian source was recovered from the exact published RC5 artifact and security-hardened in this repository at `packages/guardian`. This is its single canonical source location. RC6 includes regression tests and the public handoff contract; it remains a public preview.

From `packages/guardian`, run `npm test` and `npm pack --offline --pack-destination <output-directory>` using Node.js 22.5+ and npm 10.9.2 (the tested packaging environment). Compare the rebuilt tarball with the release SHA-256 sidecar before publication.

RC5 is historical release evidence only and is superseded by the security-hardened RC6. Do not recommend RC5 for inspection of untrusted repositories. The website update must be merged only after this release artifact and source are on `main`.

## Release rules

1. One canonical repository owns Guardian.
2. The public website may reference only the active Guardian release.
3. Every active artifact must have an integrity digest.
4. Historical RC artifacts may remain archived but must not be advertised as active.
5. A future Guardian release requires checked-in canonical source and a reproducible packaging step.
6. Guardian remains observational. AgentRiskLayer assessment and accountable human review remain the authority boundary.
