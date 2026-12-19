#!/usr/bin/env node
/**
 * SEC-02/03: read-only human review preparation. No target action execution,
 * no MCP connection, no authorisation granted or security verdict produced.
 */
import { inspectFrozenGuardianActionCoverage } from '../src/agent/guardian-frozen-action-coverage.mjs';

const args=process.argv.slice(2);
if (args.length !== 1 || args[0].startsWith('-')) {
  console.error('Usage: npm run guardian:bloc-b -- <authorised-clean-local-git-repository>');
  process.exitCode=2;
} else {
  try {
    const result=await inspectFrozenGuardianActionCoverage(args[0]);
    console.log(JSON.stringify({
      schema:'arl.guardian.bloc-b-review.v1',
      target:result.target,
      scanner_scope:result.scanner_scope,
      action_summary:result.summary,
      boundary_review:result.boundary_review,
      mcp_permission_review:result.mcp_permission_review,
      authority_notice:'Review preparation only. No security protection or MCP permission enforcement independently verified.',
    },null,2));
  } catch (error) {
    console.error('Guardian Bloc B review preparation failed: '+(error instanceof Error ? error.message : String(error)));
    process.exitCode=2;
  }
}
