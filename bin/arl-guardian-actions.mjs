#!/usr/bin/env node
import { inspectFrozenGuardianActionCoverage } from '../src/agent/guardian-frozen-action-coverage.mjs';

const args = process.argv.slice(2);
if (args.length !== 1 || args[0].startsWith('-')) {
  console.error('Usage: npm run guardian:actions -- <authorised-clean-git-repository>');
  process.exitCode = 2;
} else {
  try {
    const result = await inspectFrozenGuardianActionCoverage(args[0]);
    console.log(JSON.stringify(result, null, 2));
  } catch (error) {
    console.error('Guardian action coverage failed: ' + (error instanceof Error ? error.message : String(error)));
    process.exitCode = 2;
  }
}
