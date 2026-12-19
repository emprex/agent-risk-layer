import { freezeLocalRepository } from './tools/freeze-local-repository.mjs';
import { inspectGuardianCapabilities } from '../../packages/guardian/inspector/guardian-capabilities.mjs';
import { buildActionCoverageAnalysis } from './action-coverage-analysis.mjs';
import { buildSecurityBoundaryReviewPlan } from './security-boundary-review-plan.mjs';
import { buildMcpPermissionReview } from './mcp-permission-review.mjs';

const GIT_SHA = /^[a-f0-9]{40}$/;
function assertCleanFrozen(snapshot, phase) {
  if (!snapshot || typeof snapshot.repositoryPath !== 'string' ||
      !GIT_SHA.test(snapshot.revision || '') || snapshot.dirty !== false) {
    throw new Error('Guardian action coverage requires an exact clean Git revision ' + phase + '.');
  }
}

export async function inspectFrozenGuardianActionCoverage(repositoryPath, {
  freezeRepository = freezeLocalRepository,
  inspect = inspectGuardianCapabilities,
} = {}) {
  if (typeof repositoryPath !== 'string' || !repositoryPath.trim()) throw new TypeError('Repository path required.');
  if (typeof freezeRepository !== 'function' || typeof inspect !== 'function') throw new TypeError('Trusted inspector and freeze functions required.');
  const before = await freezeRepository(repositoryPath);
  assertCleanFrozen(before, 'before inspection');
  // Explicit action-coverage profile raises only bounded scan budgets; the
  // default public Guardian inspector retains its conservative original caps.
  const inspection = await inspect(before.repositoryPath, {profile:'action_coverage'});
  if (inspection?.target?.path !== before.repositoryPath ||
      (inspection.target.git_revision !== null && inspection.target.git_revision !== undefined &&
       inspection.target.git_revision !== before.revision)) {
    throw new Error('Guardian inspection target or passive Git revision mismatched frozen target.');
  }
  const after = await freezeRepository(repositoryPath);
  assertCleanFrozen(after, 'after inspection');
  if (after.revision !== before.revision || after.repositoryPath !== before.repositoryPath) {
    throw new Error('Repository revision or path changed during Guardian action coverage inspection.');
  }
  const projection = buildActionCoverageAnalysis(inspection, {targetRevision:before.revision});
  return {
    ...projection,
    target: { ...projection.target, git_binding:'clean_git_before_and_after_guardian_scan' },
    boundary_review:buildSecurityBoundaryReviewPlan(projection),
    mcp_permission_review:buildMcpPermissionReview(inspection,projection),
  };
}
