/**
 * ARL Guardian — deterministic capability inspector
 * Author / Founder: Guillaume Strohecker
 * Project: AgentRiskLayer (AGENTRISKLAYER LTD)
 *
 * Guardian is an observational, read-only inspection layer. It identifies
 * capability indicators and evidence locations; it does not create ARL
 * findings, assign severity, determine control applicability, or decide
 * deployment readiness. Those decisions remain subject to human ARL review.
 */

import path from 'node:path';
import { GUARDIAN_VERSION } from '../guardian/version.mjs';
import { collectMcpChainIndicators } from '../guardian/mcp-authority-chain.mjs';
import { isMcpConfigCandidate, summarizeMcpConfig } from './mcp-config-summary.mjs';
import { readBoundedRegularFile, resolveScanRoot, discoverSourceFiles, readPassiveGitIdentity } from './safe-read.mjs';

export { GUARDIAN_VERSION };
export const GUARDIAN_SCHEMA = 'arl.guardian.observations.v1';

// Hard limits keep scans bounded and predictable on customer repositories.
const DEFAULT_LIMITS = Object.freeze({
  maxFiles: 15_000,
  maxReadableFileBytes: 1_000_000,
  maxTotalReadBytes: 24_000_000,
  maxObservations: 1_000,
  maxEntries: 100_000,
  maxDepth: 64,
  maxLineCharacters: 16_384,
});

// ARL-SEC-01 explicitly opts into larger, still-bounded limits for
// read-only action inventories. Normal Guardian inspect/report/evidence limits
// and the published RC6 artifact remain unchanged.
const ACTION_COVERAGE_LIMITS = Object.freeze({
  ...DEFAULT_LIMITS,
  maxReadableFileBytes: 2_000_000,
  maxTotalReadBytes: 32_000_000,
  maxObservations: 8_000,
});

// Generated, dependency, cache, and local-state directories are excluded to
// reduce noise and to avoid inspecting data that is not part of source intent.
const IGNORED_DIRS = new Set([
  '.git', '.hg', '.svn', 'node_modules', 'vendor', 'dist', 'build', 'coverage',
  '.next', '.nuxt', '.cache', '.pytest_cache', '__pycache__', '.venv', 'venv',
  'target', 'out', '.idea', '.vscode', '.terraform', '.serverless', '.agentrisk',
]);

const TEXT_EXTENSIONS = new Set([
  '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.py', '.rb', '.go', '.rs', '.java',
  '.kt', '.kts', '.cs', '.php', '.sh', '.bash', '.zsh', '.ps1', '.json', '.jsonc',
  '.yaml', '.yml', '.toml', '.ini', '.conf', '.cfg', '.properties',
  '.env', '.dockerfile', '.tf', '.hcl', '.sql', '.swift', '.dart',
]);

const TEXT_BASENAMES = new Set([
  'dockerfile', 'makefile', 'procfile', '.env', '.env.local', '.env.development',
  '.env.test', '.env.production', 'package.json', 'pyproject.toml', 'requirements.txt',
  'mcp.json', '.mcp.json', 'claude_desktop_config.json',
]);

// Credential detection is name-based only. Guardian intentionally never emits
// the corresponding environment value into evidence or reports.
const SENSITIVE_ENV_NAME = /(?:^|_)(?:api_?key|access_?key|secret|token|password|passwd|credential|credentials|auth|private_?key)(?:$|_)/i;

// Detectors identify static capability indicators. A detector hit proves only
// that matching source evidence exists, not that an agent can reach or use it.
const DETECTORS = Object.freeze([
  {
    id: 'GUARDIAN-EXEC-001',
    capability: 'process_execution',
    observation: 'Process or shell execution capability indicator detected',
    patterns: [
      /\b(?:child_process|node:child_process)\b/,
      /(?:^|[^\w.$])(?:exec|execSync|execFile|execFileSync|spawn|spawnSync|fork)\s*\(/,
      /\b(?:child_process|childProcess)\.(?:exec|execSync|execFile|execFileSync|spawn|spawnSync|fork)\s*\(/,
      /\bsubprocess\.(?:run|Popen|call|check_call|check_output)\s*\(/,
      /^\s*(?:from\s+subprocess\s+import\b|import\s+subprocess\b)/,
      /\basyncio\.create_subprocess_(?:exec|shell)\s*\(/,
      /\bos\.system\s*\(/,
      /\bDeno\.Command\b/,
      /\bBun\.\$\b/,
    ],
  },
  {
    id: 'GUARDIAN-CODE-BRIDGE-001',
    capability: 'process_execution',
    observation: 'Agent-generated code passed to a code executor indicator detected',
    patterns: [
      /\b(?:python_executor|code_executor)\s*\(\s*(?:code_action|generated_code|action_code)\b/i,
      /\b(?:python_executor|code_executor)\.(?:execute|run)\s*\(\s*(?:code_action|generated_code|action_code)\b/i,
    ],
    agentRelevantHint: 'agent_code_execution_bridge',
  },
  {
    id: 'GUARDIAN-SHELL-ACTION-BRIDGE-001',
    capability: 'process_execution',
    observation: 'Agent delegates an action to an execution environment indicator detected',
    pathPatterns: [/(?:^|\/)agents?\.py$/i],
    patterns: [
      /\bself\._env\.communicate\s*\(/i,
    ],
    agentRelevantHint: 'agent_shell_action_bridge',
  },
  {
    id: 'GUARDIAN-NET-001',
    capability: 'outbound_network',
    observation: 'Outbound HTTP or network capability indicator detected',
    patterns: [
      /(?:from\s*['"](?:node:)?https?['"]|require\(\s*['"](?:node:)?https?['"]\s*\))/,
      /\b(?:fetch|axios\.(?:get|post|put|patch|delete|request)|got\.(?:get|post|put|patch|delete))\s*\(/,
      /\b(?:requests|httpx)\.(?:get|post|put|patch|delete|request)\s*\(/,
      /\burllib\.request\b/,
      /\b(?:WebSocket|EventSource)\s*\(/,
    ],
  },
  {
    id: 'GUARDIAN-NET-BROWSER-BRIDGE-001',
    capability: 'outbound_network',
    observation: 'Agent-facing browser tool accepts a URL target indicator detected',
    pathPatterns: [/(?:^|\/)tools?\/web_browser\/config\.ya?ml$/i],
    patterns: [
      /\bsignature:\s*["']open_site\s+<url>["']/i,
    ],
    agentRelevantHint: 'agent_browser_network_bridge',
  },
  {
    id: 'GUARDIAN-FS-001',
    capability: 'filesystem_write',
    observation: 'Filesystem mutation capability indicator detected',
    patterns: [
      /\b(?:writeFile|writeFileSync|appendFile|appendFileSync|createWriteStream|unlink|unlinkSync|rm|rmSync|rename|renameSync|mkdir|mkdirSync|copyFile|copyFileSync|truncate|truncateSync)\s*\(/,
      /\bfs\.(?:promises\.)?(?:writeFile|appendFile|unlink|rm|rename|mkdir|copyFile|truncate)\s*\(/,
      /\b(?:write_text|write_bytes|unlink|rename|mkdir|rmdir)\s*\(/,
      /\bshutil\.(?:copy|copy2|copyfile|move|rmtree)\s*\(/,
      /\bopen\s*\([^,\r\n]+,\s*(?:mode\s*=\s*)?(['"])(?:[rwax][bt]?\+|[rwax]\+[bt]?|[wax][bt]?)\1/,
    ],
  },
  {
    id: 'GUARDIAN-FS-BRIDGE-001',
    capability: 'filesystem_write',
    observation: 'Agent tool delegates filesystem mutation indicator detected',
    patterns: [
      /\bfile_system\.(?:write_file|append_file)\s*\(/i,
    ],
    agentRelevantHint: 'agent_filesystem_tool_bridge',
  },
  {
    id: 'GUARDIAN-FS-EDITOR-BRIDGE-001',
    capability: 'filesystem_write',
    observation: 'Agent-facing editor mutates a target file indicator detected',
    pathPatterns: [/(?:^|\/)tools?\/.*(?:window|editor|file)/i],
    patterns: [
      /\bself\.path\.write_(?:text|bytes)\s*\(/i,
    ],
    agentRelevantHint: 'agent_filesystem_editor_bridge',
  },
  {
    id: 'GUARDIAN-MCP-001',
    capability: 'mcp',
    observation: 'MCP server, client, SDK, or tool configuration indicator detected',
    patterns: [
      /@modelcontextprotocol\/sdk/i,
      /["']?mcpServers["']?\s*[:=]/i,
      /\bMcpServer\b/,
      /\bModelContextProtocol\b/i,
      /\bMCP\s+(?:server|client|tool)/i,
    ],
    filenamePatterns: [/^mcp\.json$/i, /^\.mcp\.json$/i, /mcp.*config.*\.json$/i],
  },
  {
    id: 'GUARDIAN-MCP-BRIDGE-001',
    capability: 'mcp',
    observation: 'MCP tool registration into an agent/tool action surface indicator detected',
    pathPatterns: [/(?:^|[\/._-])mcp(?:[\/._-]|$)/i],
    patterns: [
      /\bregister_to_tools\s*\(/i,
      /\bMCP\s+tools?\b.{0,100}\b(?:register(?:ed|ing)?|exposed|available)\b.{0,100}\b(?:agent|actions?|tools?)\b/i,
      /\b(?:register(?:ed|ing)?|exposed)\b.{0,100}\bMCP\s+tools?\b.{0,100}\b(?:agent|actions?|tools?)\b/i,
    ],
    agentRelevantHint: 'mcp_tool_bridge',
  },
  // ARL-SEC-01: extend the existing bounded Guardian scanner, not a second scanner.
  // These text indicators never establish runtime reachability or enforcement.
  {
    id: 'GUARDIAN-FS-READ-001',
    capability: 'filesystem_read',
    observation: 'Filesystem read API indicator detected',
    patterns: [
      /\b(?:readFile|readFileSync|createReadStream|read_text|read_bytes)\s*\(/,
      /\bfs\.promises\.readFile\s*\(/,
      /\b(?:Path\([^)]*\)\.)?read_(?:text|bytes)\s*\(/,
      /\bopen\s*\([^,\r\n]+\s*,\s*(?:mode\s*=\s*)?['"]r[bt]?['"]/,
    ],
  },
  {
    id: 'GUARDIAN-MCP-CALL-001',
    capability: 'mcp_tool_call',
    observation: 'MCP tool call API indicator detected',
    patterns: [
      /\b(?:callTool|call_tool)\s*\(/,
      /\bCallToolRequest\s*\(/,
    ],
  },
  {
    id: 'GUARDIAN-DB-001',
    capability: 'database_operation',
    observation: 'Database operation API indicator detected',
    patterns: [
      /\b(?:cursor|connection|pool|db)\.(?:execute|query|run|exec)\s*\(/,
      /\bprisma\.[A-Za-z_][\w]*\.(?:create|update|delete|findMany|findFirst|findUnique)\s*\(/,
    ],
  },
  {
    id: 'GUARDIAN-MAIL-001',
    capability: 'email_operation',
    observation: 'Email dispatch API indicator detected',
    patterns: [
      /\b(?:sendMail|send_mail|sendMessage)\s*\(/,
      /\bmessages\.send\s*\(/,
    ],
  },
  {
    id: 'GUARDIAN-FIN-001',
    capability: 'financial_operation',
    observation: 'Payment or financial mutation API indicator detected',
    patterns: [
      /\b(?:paymentIntents|charges|transfers|refunds)\.create\s*\(/,
      /\b(?:capturePayment|refundPayment|initiateTransfer)\s*\(/,
    ],
  },
  {
    id: 'GUARDIAN-DESTRUCT-001',
    capability: 'destructive_action',
    observation: 'Destructive filesystem API indicator detected',
    patterns: [
      /\b(?:unlink|unlinkSync|rm|rmSync|rmdir|rmdirSync|shutil\.rmtree)\s*\(/,
      /\bfs\.(?:promises\.)?(?:unlink|rm|rmdir)\s*\(/,
    ],
  },
  {
    id: 'GUARDIAN-PERMISSION-001',
    capability: 'approval_or_boundary_control',
    observation: 'Permission or policy check name indicator detected',
    patterns: [/\b(?:checkPermission|hasPermission|assertPermission|enforcePolicy|check_policy|policyDecision)\b/],
  },
  {
    id: 'GUARDIAN-AUTHN-001',
    capability: 'approval_or_boundary_control',
    observation: 'Authentication check name indicator detected',
    patterns: [/\b(?:authenticateUser|requireAuthentication|verifySession|verifyToken|require_authentication)\b/],
  },
  {
    id: 'GUARDIAN-AUTHZ-001',
    capability: 'approval_or_boundary_control',
    observation: 'Authorization check name indicator detected',
    patterns: [/\b(?:authorizeAction|checkAuthorization|requireAuthorization|authorize_action|check_authorization)\b/],
  },
  {
    id: 'GUARDIAN-RECEIPT-001',
    capability: 'approval_or_boundary_control',
    observation: 'Audit or receipt generation name indicator detected',
    patterns: [/\b(?:emitAuditEvent|writeAuditLog|recordReceipt|emitReceipt|audit_log|execution_receipt)\b/],
  },
  {
    id: 'GUARDIAN-APPROVAL-001',
    capability: 'approval_or_boundary_control',
    observation: 'Approval, allow/deny, sandbox, or bounded-target control indicator detected',
    patterns: [
      /\b(?:requireApproval|requiresApproval|approvalRequired|humanApproval|approvalGate)\b/i,
      /\b(?:require_confirmation|requires_confirmation|human_in_the_loop)\b/i,
      /\b(?:allowlist|allowList|denylist|denyList)\b/,
      /\b(?:sandbox|boundedTargets?|bounded_targets?)\b/i,
    ],
  },
]);

/**
 * Inspect a repository without executing target code.
 *
 * The function reads bounded text files, records static indicators, preserves
 * exact file/line evidence, and returns observations for later human review.
 */
export function inspectGuardianCapabilities(rootInput = '.', options = {}) {
  const root = resolveScanRoot(rootInput);
  const profile = options.profile ?? 'standard';
  if (!['standard', 'action_coverage'].includes(profile)) {
    throw new Error('Invalid Guardian inspection profile.');
  }
  const allowedLimits = profile === 'action_coverage' ? ACTION_COVERAGE_LIMITS : DEFAULT_LIMITS;
  const limits = { ...allowedLimits };
  for (const [key, value] of Object.entries(options.limits || {})) {
    if (!Object.hasOwn(allowedLimits, key) || !Number.isSafeInteger(value) || value < 1 || value > allowedLimits[key]) {
      throw new Error(`Invalid Guardian limit: ${key}`);
    }
    limits[key] = value;
  }
  const inventory = discoverSourceFiles(root, limits, IGNORED_DIRS, isReadableTextCandidate);
  const observations = [];
  const seen = new Set();
  const pythonFiles = [];
  const mcpConfigFiles = [];
  let mcpConfigCount = 0;
  let mcpConfigsSkippedLimit = 0;
  let observationLimitReached = false;
  let filesRead = 0;
  let bytesRead = 0;
  let filesSkippedRead = 0;
  let filesSkippedBinary = 0;
  let linesSkippedTooLong = 0;
  const record = (observation) => {
    const key = [observation.detector_id, observation.observation, observation.evidence.path,
      observation.evidence.line_start, observation.evidence.line_end].join('\u0000');
    if (seen.has(key)) return;
    if (observations.length >= limits.maxObservations) {
      observationLimitReached = true;
      return;
    }
    seen.add(key);
    observations.push(observation);
  };

  for (const file of inventory.files) {
    const remaining = limits.maxTotalReadBytes - bytesRead;
    if (remaining < 0 || file.size > remaining) {
      inventory.filesSkippedLimit += 1;
      inventory.truncated = true;
      continue;
    }
    const read = readBoundedRegularFile(root, file.relativePath, Math.min(limits.maxReadableFileBytes, remaining), file);
    if (!read) {
      filesSkippedRead += 1;
      continue;
    }
    bytesRead += read.bytes;
    filesRead += 1;
    const text = read.text;
    if (text.includes('\u0000')) {
      filesSkippedBinary += 1;
      continue;
    }
    if (isMcpConfigCandidate(file.relativePath)) {
      mcpConfigCount++;
      if (mcpConfigFiles.length < 32) {
        mcpConfigFiles.push(summarizeMcpConfig(file.relativePath, text));
      } else {
        mcpConfigsSkippedLimit++;
      }
    }
    const basename = path.basename(file.relativePath);
    if (basename.toLowerCase().endsWith('.py')) pythonFiles.push({ relativePath: file.relativePath, text: text.split(/\r?\n/).map(line => line.length > limits.maxLineCharacters ? '' : line).join('\n') });
    const envFile = basename.toLowerCase() === '.env' || basename.toLowerCase().startsWith('.env.');
    if (!envFile) {
      for (const detector of DETECTORS) {
        if (!detectorAppliesToPath(detector, file.relativePath)) continue;
        if (detector.filenamePatterns?.some((pattern) => pattern.test(basename))) {
          record(makeObservation(detector, file.relativePath, 1));
        }
      }
    }
    const lines = text.split(/\r?\n/);
    for (let index = 0; index < lines.length; index += 1) {
      const line = lines[index];
      const lineNumber = index + 1;
      if (line.length > limits.maxLineCharacters) { linesSkippedTooLong++; continue; }
      // Obvious line comments are ignored. Other textual matches remain heuristic,
      // never proof of execution, reachability, or authority.
      if (/^\s*(?:#|\/\/|\/\*|\*|<!--)/.test(line)) continue;
      if (!envFile) {
        for (const detector of DETECTORS) {
          if (!detectorAppliesToPath(detector, file.relativePath)) continue;
          if (detector.patterns.some((pattern) => pattern.test(line))) {
            record(makeObservation(detector, file.relativePath, lineNumber));
          }
        }
      }
      for (const envName of extractSensitiveEnvironmentReferences(line, basename, envFile)) {
        record({
          detector_id: 'GUARDIAN-CRED-001',
          capability: 'credential_reference',
          observation: `Credential-like environment variable reference detected: ${envName}`,
          evidence_kind: 'text_indicator',
          evidence: { path: file.relativePath, line_start: lineNumber, line_end: lineNumber },
          review_required: true,
        });
      }
    }
  }
  // Reuse the exact same bounded input, not a second traversal. Correlations
  // compete for the same observation budget and cannot prove authority.
  for (const observation of collectMcpChainIndicators(pythonFiles)) record(observation);
  observations.sort(compareObservations);
  return {
    schema: GUARDIAN_SCHEMA,
    guardian: {
      version: GUARDIAN_VERSION,
      authority: 'observational_only',
      determines_findings: false,
      determines_severity: false,
      determines_readiness: false,
    },
    target: { path: root, ...readPassiveGitIdentity(root) },
    scope: {
      files_considered: inventory.files.length,
      files_read: filesRead,
      files_skipped_too_large: inventory.filesSkippedTooLarge,
      files_skipped_too_large_examples: inventory.oversizeCandidates,
      files_skipped_limit: inventory.filesSkippedLimit,
      files_skipped_read: filesSkippedRead,
      files_skipped_binary: filesSkippedBinary,
      lines_skipped_too_long: linesSkippedTooLong,
      entries_skipped_unsafe: inventory.entriesSkippedUnsafe,
      entries_considered: inventory.entriesConsidered,
      total_bytes_readable: inventory.totalBytes,
      total_bytes_read: bytesRead,
      observations_limit: limits.maxObservations,
      observations_truncated: observationLimitReached,
      truncated: inventory.truncated || mcpConfigsSkippedLimit > 0 || observationLimitReached || filesSkippedRead > 0 || filesSkippedBinary > 0 || linesSkippedTooLong > 0,
    },
    summary: { ...summarise(observations), review_required: true },
    mcp_config_inventory: {
      schema:'arl.guardian.mcp-config-indicators.v1',
      files_detected:mcpConfigCount,
      files_skipped_config_limit:mcpConfigsSkippedLimit,
      max_config_files:32,
      files:mcpConfigFiles,
      raw_secret_values_emitted:false,
      enforcement_verified:false,
    },
    observations,
    authority_notice: 'Guardian reports textual indicators only. No agent authority or deployment readiness is established. Human ARL review is required.',
  };
}

function isReadableTextCandidate(name) {
  const lower = name.toLowerCase();
  if (TEXT_BASENAMES.has(lower)) return true;
  if (lower.startsWith('.env.')) return true;
  return TEXT_EXTENSIONS.has(path.extname(lower));
}

function detectorAppliesToPath(detector, relativePath) {
  return !detector.pathPatterns || detector.pathPatterns.some((pattern) => pattern.test(relativePath));
}

function makeObservation(detector, relativePath, lineNumber) {
  return {
    detector_id: detector.id,
    capability: detector.capability,
    observation: detector.observation,
    evidence_kind: 'text_indicator',
    evidence: {
      path: relativePath,
      line_start: lineNumber,
      line_end: lineNumber,
    },
    ...(detector.agentRelevantHint ? { agent_relevant_hint: detector.agentRelevantHint } : {}),
    review_required: true,
  };
}

function extractSensitiveEnvironmentReferences(line, basename, envFile) {
  const names = new Set();
  const patterns = [
    /\bprocess\.env\.([A-Za-z_][A-Za-z0-9_]*)/g,
    /\bprocess\.env\[['"]([A-Za-z_][A-Za-z0-9_]*)['"]\]/g,
    /\bDeno\.env\.get\(\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]\s*\)/g,
    /\bos\.getenv\(\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]\s*\)/g,
    /\bos\.environ(?:\.get\(\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]|\[\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]\s*\])/g,
  ];
  for (const pattern of envFile ? [] : patterns) {
    for (const match of line.matchAll(pattern)) {
      const name = match[1] || match[2];
      if (name && SENSITIVE_ENV_NAME.test(name)) names.add(name);
    }
  }

  if (envFile) {
    const match = line.match(/^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=/);
    if (match && SENSITIVE_ENV_NAME.test(match[1])) names.add(match[1]);
  }
  return [...names].sort();
}

function compareObservations(left, right) {
  return left.detector_id.localeCompare(right.detector_id)
    || left.evidence.path.localeCompare(right.evidence.path)
    || left.evidence.line_start - right.evidence.line_start
    || left.observation.localeCompare(right.observation);
}

function summarise(observations) {
  const capabilityCounts = {};
  for (const observation of observations) {
    capabilityCounts[observation.capability] = (capabilityCounts[observation.capability] || 0) + 1;
  }
  return {
    observation_count: observations.length,
    capabilities: Object.fromEntries(Object.entries(capabilityCounts).sort(([a], [b]) => a.localeCompare(b))),
    review_required: observations.length > 0,
  };
}

