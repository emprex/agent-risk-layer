// Static text correlations only. Input comes from the already bounded inspector.
// Even a matched chain can be fabricated, unreachable, shadowed, or disabled.
export function collectMcpChainIndicators(inputFiles) {
  const files = inputFiles.map(file => ({ ...file, text: maskPythonNonCode(file.text) }));
  const match = findMcpAuthorityChain(files);
  if (!match) return [];
  return [
    makeObservation('GUARDIAN-MCP-AUTHORITY-SOURCE-001', 'Possible agent tool-selection and delegation indicator', match.source),
    makeObservation('GUARDIAN-MCP-AUTHORITY-BRIDGE-001', 'Possible MCP tool bridge indicator', match.bridge),
    makeObservation('GUARDIAN-MCP-AUTHORITY-RESOLVER-001', 'Possible MCP client tool resolver indicator', match.resolver),
    makeObservation('GUARDIAN-MCP-AUTHORITY-SINK-001', 'Possible correlated MCP tools/call request indicator; authority not established', match.sink),
  ];
}

function findMcpAuthorityChain(files) {
  const byPath = new Map(files.map((file) => [file.relativePath, file]));

  for (const source of files) {
    if (!isAgentRuntimePath(source.relativePath)) continue;
    if (!hasAgentToolSelection(source.text)) continue;

    const callToolImport = source.text.match(/\bfrom\s+([A-Za-z_][A-Za-z0-9_.]*)\s+import\s+call_tool\b/);
    if (!callToolImport) continue;
    const bridgePath = moduleToPythonPath(callToolImport[1]);
    const bridge = byPath.get(bridgePath);
    if (!bridge || !isToolBridge(bridge.text)) continue;

    const managerImport = bridge.text.match(/\bfrom\s+([A-Za-z_][A-Za-z0-9_.]*\.mcp_clients\.McpClientManager)\s+import\s+ClientManager\b/);
    if (!managerImport) continue;
    const managerPath = moduleToPythonPath(managerImport[1]);
    const resolver = byPath.get(managerPath);
    if (!resolver || !isMcpToolResolver(resolver.text)) continue;

    const managerSuffix = '/McpClientManager.py';
    if (!managerPath.endsWith(managerSuffix)) continue;
    const mcpClientPrefix = `${managerPath.slice(0, -'McpClientManager.py'.length)}`;
    const sink = files.find((file) => (
      file.relativePath.startsWith(mcpClientPrefix)
      && isMcpToolCallSink(file.text)
    ));
    if (!sink) continue;

    return {
      source: evidenceAt(source, /\bawait\s+call_tool\s*\(\s*tool_name\b/),
      bridge: evidenceAt(bridge, /\bget_client_from_tool\s*\(/),
      resolver: evidenceAt(resolver, /\bclient\.session\.list_tools\s*\(/),
      sink: evidenceAt(sink, /\bmethod\s*=\s*["']tools\/call["']/),
    };
  }

  return null;
}

function hasAgentToolSelection(text) {
  const modelToolSignal = /\b(?:tool_calls|tool_use)\b/i.test(text);
  const selectedToolName = /\btool_name\s*=\s*(?:tool_call\.function\.name|item\.name)\b/.test(text);
  const delegatedCall = /\bawait\s+call_tool\s*\(\s*tool_name\b/.test(text);
  return modelToolSignal && selectedToolName && delegatedCall;
}

function isToolBridge(text) {
  return /\b(?:async\s+def|def)\s+call_tool\s*\(/.test(text)
    && /\bClientManager\.get_client_from_tool\s*\(/.test(text)
    && /\b(?:return\s+)?await\s+session\.call_tool\s*\(/.test(text);
}

function isMcpToolResolver(text) {
  return /\b(?:async\s+def|def)\s+get_client_from_tool\s*\(/.test(text)
    && /\bclient\.session\.list_tools\s*\(/.test(text)
    && /\bclient_tool\.name\s*==\s*tool\b/.test(text);
}

function isMcpToolCallSink(text) {
  return /\bCallToolRequest\s*\(/.test(text)
    && /\bmethod\s*=\s*["']tools\/call["']/.test(text);
}

function isAgentRuntimePath(relativePath) {
  return relativePath.split('/').some((segment) => (
    /^(?:agent|agents|agent_worker|agentworker|worker|workers)$/i.test(segment)
  ));
}

function moduleToPythonPath(moduleName) {
  return `${moduleName.replaceAll('.', '/')}.py`;
}

function evidenceAt(file, pattern) {
  const lines = file.text.split(/\r?\n/);
  const index = lines.findIndex((line) => pattern.test(line));
  const line = index >= 0 ? index + 1 : 1;
  return { path: file.relativePath, line_start: line, line_end: line };
}

function makeObservation(detectorId, observation, evidence) {
  return {
    detector_id: detectorId,
    capability: 'mcp',
    observation,
    evidence_kind: 'correlated_text_indicator',
    agent_relevant_hint: 'mcp_possible_tool_call_chain',
    evidence,
    review_required: true,
  };
}

// Lightweight masking, not a Python parser. Preserve physical line numbers.
// Only the exact tools/call literal is retained for the request-pattern match.
function maskPythonNonCode(text) {
  const pieces = [];
  let cursor = 0;
  const special = /[#'"]/g;
  let match;
  while ((match = special.exec(text))) {
    const start = match.index;
    pieces.push(text.slice(cursor, start));
    const ch = match[0];
    let end = start + 1;
    if (ch === '#') {
      const newline = text.indexOf('\n', end);
      end = newline === -1 ? text.length : newline;
    } else {
      const quote = text.startsWith(ch.repeat(3), start) ? ch.repeat(3) : ch;
      end = start + quote.length;
      while (end < text.length && !text.startsWith(quote, end)) {
        if (text[end] === '\\') end += Math.min(2, text.length - end);
        else if (quote.length === 1 && text[end] === '\n') break;
        else end++;
      }
      if (text.startsWith(quote, end)) end += quote.length;
    }
    const literal = text.slice(start, end);
    pieces.push(literal === '"tools/call"' || literal === "'tools/call'" ? literal : literal.replace(/[^\r\n]/g, ' '));
    cursor = end;
    special.lastIndex = end;
  }
  pieces.push(text.slice(cursor));
  return pieces.join('');
}
