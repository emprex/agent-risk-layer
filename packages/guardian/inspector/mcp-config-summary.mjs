/**
 * ARL-SEC-03: bounded, private-safe MCP configuration indicators.
 * Invoked on the text already read by Guardian's canonical safe scanner.
 * No transport is opened; no MCP server or tool is executed.
 */
import { createHash } from 'node:crypto';
import path from 'node:path';

const sha256 = (s) => createHash('sha256').update(s).digest('hex');
const MAX_SERVERS_PER_CONFIG = 128;
const TRANSPORT_TYPES = new Set(['stdio','sse','http','streamable-http','streamable_http']);
const hasOwn = (obj,key) => Object.hasOwn(obj,key);
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);

export function isMcpConfigCandidate(relativePath) {
  if (typeof relativePath !== 'string') return false;
  const name = path.posix.basename(relativePath.replaceAll('\\','/')).toLowerCase();
  return /^(?:\.mcp|mcp(?:[-_]?servers?|[-_]?config)?|claude_desktop_config)\.(?:json|jsonc|yaml|yml)$/.test(name);
}

function transportOf(entry) {
  const explicit = typeof entry.type === 'string' ? entry.type.toLowerCase()
    : typeof entry.transport === 'string' ? entry.transport.toLowerCase() : null;
  if (explicit && TRANSPORT_TYPES.has(explicit)) {
    return explicit === 'stdio' ? 'STDIO_DECLARED' : 'REMOTE_DECLARED';
  }
  if (typeof entry.command === 'string') return 'STDIO_DECLARED';
  if (typeof entry.url === 'string' || typeof entry.endpoint === 'string') return 'REMOTE_DECLARED';
  return 'UNSPECIFIED';
}

function approvalOf(entry) {
  for (const key of ['requireApproval','requiresApproval','approvalRequired','humanApproval','require_confirmation']) {
    if (hasOwn(entry,key) && typeof entry[key] === 'boolean') {
      return entry[key] ? 'DECLARED_REQUIRED' : 'DECLARED_NOT_REQUIRED';
    }
  }
  return 'NOT_DECLARED';
}

function toolDeclaration(entry) {
  const list = [entry.allowedTools,entry.allowed_tools,entry.toolAllowlist,entry.tools,
    object(entry.permissions) ? entry.permissions.allowedTools : null]
    .find(v => Array.isArray(v) || typeof v === 'string');
  if (Array.isArray(list)) {
    return { present:true, declared_count:list.length,
      wildcard_declared:list.some(v=>v==='*') };
  }
  if (typeof list === 'string') {
    return { present:true, declared_count:list.length > 0 ? 1 : 0,
      wildcard_declared:list === '*' };
  }
  return {present:false,declared_count:null,wildcard_declared:false};
}
function scopesOf(entry) {
  const list = entry.scopes ?? entry.scope ?? (object(entry.permissions) ? entry.permissions.scopes : null);
  return {
    present:Array.isArray(list) || typeof list === 'string',
    wildcard_declared:Array.isArray(list) ? list.includes('*') : list === '*',
    declared_count:Array.isArray(list) ? list.length : typeof list === 'string' ? 1 : null,
  };
}

export function summarizeMcpConfig(relativePath, text) {
  if (!isMcpConfigCandidate(relativePath)) return null;
  if (typeof text !== 'string' || text.length > 2_000_000) {
    throw new TypeError('MCP configuration requires bounded text.');
  }
  const source = {
    path:relativePath,
    content_sha256:sha256(text),
    content_digest_kind:'source_file_sha256',
  };
  const base = {source,server_count:0,servers:[],server_items_skipped:0, status:'UNRECOGNIZED',
    privacy:'metadata_only_no_raw_commands_args_urls_env_or_tool_names'};
  if (!relativePath.toLowerCase().endsWith('.json')) {
    return {...base,status:'UNSUPPORTED_FORMAT'};
  }
  let parsed;
  try { parsed=JSON.parse(text); }
  catch { return {...base,status:'INVALID_JSON'}; }
  if (!object(parsed)) return {...base,status:'UNRECOGNIZED_STRUCTURE'};
  const map = object(parsed.mcpServers) ? parsed.mcpServers :
    object(parsed.servers) ? parsed.servers :
    object(parsed.mcp) && object(parsed.mcp.servers) ? parsed.mcp.servers : null;
  if (!map) return {...base,status:'NO_RECOGNIZED_SERVER_MAP'};
  const entries=Object.entries(map).sort(([a],[b])=>a.localeCompare(b));
  const servers=[];
  for (const [name, entry] of entries.slice(0,MAX_SERVERS_PER_CONFIG)) {
    const server_id=sha256(relativePath+'\0'+name);
    if (!object(entry)) {
      servers.push({server_id,record_status:'MALFORMED_ENTRY',
        transport:'UNSPECIFIED',approval_declaration:'NOT_DECLARED',
        tool_allowlist:{present:false,declared_count:null,wildcard_declared:false},
        scope_declaration:{present:false,declared_count:null,wildcard_declared:false},
        environment_keys_count:null,remote_endpoint_declared:false,local_command_declared:false,
        review_indicators:['MALFORMED_SERVER_DECLARATION']});
      continue;
    }
    const transport=transportOf(entry),approval=approvalOf(entry);
    const toolAllowlist=toolDeclaration(entry),scopes=scopesOf(entry);
    const indicators=[];
    if (!toolAllowlist.present) indicators.push('TOOL_ALLOWLIST_NOT_DECLARED');
    if (toolAllowlist.wildcard_declared) indicators.push('WILDCARD_TOOL_DECLARATION');
    if (scopes.wildcard_declared) indicators.push('WILDCARD_SCOPE_DECLARATION');
    if (approval === 'NOT_DECLARED') indicators.push('APPROVAL_NOT_DECLARED');
    if (approval === 'DECLARED_NOT_REQUIRED') indicators.push('APPROVAL_DECLARED_NOT_REQUIRED');
    if (transport === 'UNSPECIFIED') indicators.push('TRANSPORT_UNSPECIFIED');
    servers.push({
      server_id,record_status:'PARSED',
      transport,approval_declaration:approval,
      tool_allowlist:toolAllowlist,scope_declaration:scopes,
      environment_keys_count:object(entry.env) ? Object.keys(entry.env).length : 0,
      remote_endpoint_declared:typeof entry.url === 'string' || typeof entry.endpoint === 'string',
      local_command_declared:typeof entry.command === 'string',
      review_indicators:indicators,
    });
  }
  return {...base,status:entries.length>MAX_SERVERS_PER_CONFIG?'SERVER_LIMIT':'PARSED',
    server_count:entries.length,server_items_skipped:Math.max(0,entries.length-MAX_SERVERS_PER_CONFIG),
    servers};
}
