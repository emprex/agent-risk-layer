import { createHash } from 'node:crypto';

// Read-only source candidate discovery; NOT a runtime or authorisation verifier.
const RULES = [
  ['filesystem_read', /\b(?:readFile(?:Sync)?|createReadStream|openSync)\s*\(/],
  ['filesystem_write', /\b(?:writeFile(?:Sync)?|appendFile(?:Sync)?|createWriteStream|unlink(?:Sync)?|rm(?:Sync)?)\s*\(/],
  ['process_execution', /\b(?:exec(?:File|Sync|FileSync)?|spawn(?:Sync)?|subprocess\.(?:run|Popen|call|check_output)|os\.system)\s*\(/],
  ['network_request', /\b(?:fetch|axios\.(?:get|post|put|delete|patch|request)|requests\.(?:get|post|put|delete|patch|request)|httpx\.(?:get|post|put|delete|patch|request))\s*\(/],
  ['mcp_tool_call', /\b(?:callTool|call_tool)\s*\(/],
  ['database_operation', /\b(?:cursor\.execute|connection\.execute|db\.(?:run|exec|query)|pool\.query)\s*\(/],
  ['credential_access', /\b(?:process\.env\.[a-zA-Z_]\w*|os\.environ(?:\[|\.get\s*\())/],
  ['email_operation', /\b(?:sendMail|send_mail|sendMessage|messages\.send)\s*\(/],
  ['financial_operation', /\b(?:paymentIntents\.create|charges\.create|transfers\.create|refunds\.create)\s*\(/],
];
const sha256 = (value) => createHash('sha256').update(value).digest('hex');
export function analyseActionCoverage(files, { maxFileBytes = 512000, maxLines = 20000 } = {}) {
  if (!Array.isArray(files)) throw new TypeError('files must be an array');
  if (![maxFileBytes, maxLines].every((n) => Number.isSafeInteger(n) && n > 0)) throw new TypeError('invalid limits');
  const actions = [], skipped = [];
  const entries = [...files].sort((a, b) => String(a?.path).localeCompare(String(b?.path), 'en'));
  for (const file of entries) {
    if (typeof file?.path !== 'string' || typeof file?.content !== 'string') throw new TypeError('invalid file entry');
    if (file.path.startsWith('/') || file.path.includes('\0') || file.path.split(/[\\/]/).includes('..')) throw new TypeError('unsafe path');
    if (!/\.(?:cjs|js|jsx|mjs|py|ts|tsx)$/i.test(file.path)) { skipped.push({path:file.path,reason:'unsupported_extension'}); continue; }
    if (Buffer.byteLength(file.content, 'utf8') > maxFileBytes) { skipped.push({path:file.path,reason:'size_limit'}); continue; }
    const lines = file.content.split(/\r?\n/);
    if (lines.length > maxLines) { skipped.push({path:file.path,reason:'line_limit'}); continue; }
    lines.forEach((line, i) => {
      if (/^\s*(?:\/\/|#|\*|\/\*)/.test(line)) return;
      for (const [action_type, pattern] of RULES) {
        if (!pattern.test(line)) continue;
        const digest = sha256(line);
        const action_id = sha256([file.path, i + 1, action_type, digest].join('\0'));
        actions.push({
          action_id, action_type,
          source_reference:{path:file.path,line:i+1,sha256:digest},
          detection:'static_candidate', coverage_status:'UNKNOWN', verification_status:'NOT_TESTED',
          evidence_reference:'sha256:'+digest,
          rationale:'API-pattern candidate; runtime execution and policy enforcement have not been independently verified.'
        });
      }
    });
  }
  return {
    schema_version:'arl.action-coverage.v1', assessment_mode:'read_only_static',
    summary:{candidates:actions.length,files_scanned:entries.length-skipped.length,files_skipped:skipped.length,protected_verified:0},
    actions, skipped,
    limitations:[
      'Static pattern matches may be false positives or dead code.',
      'Wrappers and dynamic calls may be missed; scan coverage is not exhaustive.',
      'UNKNOWN is not proof of missing enforcement; no candidate is automatically PROTECTED or UNPROTECTED.',
      'No runtime action was executed or independently observed.'
    ]
  };
}
