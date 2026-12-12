// ARL read-only preparation of a human source review for a frozen criterion.
// This is a bounded, deterministic discovery aid, NOT proof, a control verdict,
// a reproduction of the stored T04 projection, or execution of target code.
import {spawnSync} from 'node:child_process';

const SHA=/^[a-f0-9]{40}$/;
const SAFE_PATH=/^[a-zA-Z0-9_./-]{1,220}$/;
const CODE_EXT=/\.(?:py|js|mjs|cjs|ts|tsx|go|rs|java|rb|cs|php|sh)$/i;
const PATHS=['*.py','*.js','*.mjs','*.cjs','*.ts','*.tsx','*.go','*.rs','*.java',
  '*.rb','*.cs','*.php','*.sh','*.md','*.rst','*.toml','*.yaml','*.yml','*.json',
  '*.ini','*.conf','*.cfg','Dockerfile','README'];
const TOPICS=[
  [/authenticat|credential|session verification|identity.provider/i,
    'authenticat|require[_-]?auth|verify[_-]?(token|jwt|session)|validate[_-]?(token|session|credential)|jwt|bearer|unauthorized|middleware|session[_-]?(id|token)|401'],
  [/authori[sz]|permission|privileg|access.control|role.based/i,
    'authori[sz]|permission|privileg|access[_-]?control|allowlist|denylist|rbac|scope|403'],
  [/prompt|instruction|injection|untrusted input/i,
    'system[_-]?(prompt|message)|prompt|instruction|untrusted|sanitize|injection|role'],
  [/tool|plugin|mcp|function.call|capabilit/i,
    'tool[_-]?(call|registry|name|definition)|tool|plugin|mcp|function[_-]?call|capabilit'],
  [/secret|credential|key.management|workload.identity/i,
    'secret|credential|api[_-]?key|issuer|audience|verify[_-]?jwt|mtls|rotate|revok'],
  [/network|egress|destination|webhook|outbound|ssrf/i,
    'egress|outbound|allowlist|denylist|urlparse|hostname|webhook|proxy|ssrf'],
  [/dependency|lockfile|provenance|version|build.artifact/i,
    'dependenc|lockfile|checksum|sha256|signature|provenance|version'],
  [/sandbox|execution|filesystem|command|shell|isolation/i,
    'sandbox|subprocess|exec|shell|isolation|path[_-]?traversal|workspace|container'],
  [/memory|vector|retention|privacy|redaction|data.classification/i,
    'memory|vector|retention|redact|privacy|classif|namespace|encrypt'],
  [/logging|audit|telemetry|monitor|alert|incident/i,
    'audit|logging|logger|telemetry|metric|alert|incident|event'],
  [/limit|quota|budget|billing|concurren|timeout|retry|loop|recovery/i,
    'limit|quota|budget|billing|concurren|lock|timeout|retry|backoff|recovery'],
  [/policy|approval|governance|rollback|remediation|retest/i,
    'policy|approval|governance|rollback|remediation|retest|review']
];
const STOP=new Set(('assessed system exact version environment scope source configuration evidence control relevant current including each actual applicable representative operation operations requirement requirements policy review records record documented documentation observed positive negative expected verified material security approved human accountable').split(' '));
const privatePath=p=>/(?:^|\/)(?:\.git|\.env(?:$|\.(?!example$|sample$|template$))|secrets?(?:[._-]|\/|$)|credentials?\.(?:json|ya?ml|ini)|id_rsa|id_ed25519)(?:\/|$|[^/]*$)/i.test(p)
  || /\.(?:pem|key|p12|pfx|jks|kdbx)$/i.test(p);
const secretLike=s=>/-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:api[_-]?key|client[_-]?secret|password|access[_-]?token)\s*[:=]\s*["'][^"'\r\n]{8,}["']|(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16})/i.test(s);

// Broad terms such as version/review/policy can locate text, but are not
// enough to establish relevance. Documentary requirements need an indicator
// of their particular subject. This is a conservative deterministic gate,
// not a claim of semantic understanding, evidence acceptance or enforcement.
const GENERIC=new Set(('version versions versioned review reviewed reviewing policy policies governance approved approval documented documentation source sources configuration configurations relevant evidence recorded required requirement requirements implementation implementing governing applicable actual controls control exact system environment scope material specific security accountable human versioning verify verification').split(' '));
const PROHIBITED_REQUIREMENT=/prohibited[- ]use|harm[- ]boundar|prohibited boundar/i;
const PROHIBITED_SEARCH='prohibited[-_ ]+uses?|prohibited[-_ ]+boundar(y|ies)|unacceptable[-_ ]+uses?|forbidden[-_ ]+(uses?|actions?|activities)|disallowed[-_ ]+(uses?|actions?|activities)|harm[-_ ]+boundar(y|ies)|acceptable[-_ ]+use|misuse|harmful[-_ ]+(uses?|activities|actions?)';
const PROHIBITED_SUBJECT=new RegExp(PROHIBITED_SEARCH,'i');
const RESTRICTION=/\b(?:prohibited|forbidden|disallowed|unacceptable|must not|shall not|may not|never|not permitted|not allowed|ban(?:ned|s)?|deny|refuse|restrict(?:ed|ion|ions)?)\b/i;
function specificWords(requirement){
  return [...new Set(requirement.toLowerCase().match(/[a-z][a-z0-9]{3,}/g)||[])]
    .filter(w=>!STOP.has(w)&&!GENERIC.has(w)&&!/^arl|^kb/.test(w)).slice(0,12);
}
function relevantSignals(requirement,excerpt,preferDocs,signals){
  if(PROHIBITED_REQUIREMENT.test(requirement))
    return PROHIBITED_SUBJECT.test(excerpt)&&RESTRICTION.test(excerpt);
  if(preferDocs)
    return specificWords(requirement).some(w=>new RegExp('\\b'+w+'(?:s|es)?\\b','i').test(excerpt));
  return signals.some(s=>!GENERIC.has(s.toLowerCase()));
}
function patternsFor(requirement,preferDocs){
  if(PROHIBITED_REQUIREMENT.test(requirement))return [PROHIBITED_SEARCH];
  if(preferDocs)return specificWords(requirement);
  // Use the reviewed requirement, not a caller-supplied shell expression.
  // For implementation evidence prefer matching technical groups over generic
  // words. The results are suggestions, never inferred enforcement.
  const topic=TOPICS.filter(([match])=>match.test(requirement)).slice(0,2)
    .map(([,pattern])=>pattern);
  const words=[...new Set(requirement.toLowerCase().match(/[a-z][a-z0-9]{4,}/g)||[])]
    .filter(w=>!STOP.has(w)&&!GENERIC.has(w)&&!/^arl|^kb/.test(w)).slice(0,8);
  return [...new Set([...topic,...words])].slice(0,32);
}

function runGit(repo,args){
  return spawnSync('git',['-C',repo,...args],{encoding:'utf8',timeout:6000,
    maxBuffer:2*1024*1024,stdio:['ignore','pipe','pipe']});
}
function exactHead(repo,sha){
  const result=runGit(repo,['rev-parse','HEAD']);
  if(result.error||result.status!==0||result.stdout.trim()!==sha)
    throw Error('Frozen source review: target HEAD changed or is unavailable');
}
function gap(reason,limitations,status){
  return {disposition:'evidence_gap',source_path:null,source_start_line:null,
    source_end_line:null,rationale:reason,limitations,discovery_status:status,
    source_reference:null,source_excerpt_sha256:null,preview_excerpt:null};
}

export function prepareFrozenSourceReview({repositoryPath,targetSha,requirement,collectors,
  readExcerpt}={}){
  if(typeof repositoryPath!=='string'||!SHA.test(targetSha||'')||
     typeof requirement!=='string'||!requirement.trim()||requirement.length>2000||
     !Array.isArray(collectors)||!collectors.length||typeof readExcerpt!=='function')
    throw Error('Frozen source review: exact target and canonical criterion required');
  exactHead(repositoryPath,targetSha);
  if(collectors.includes('target_identity')&&collectors.length===1)
    return gap('ARL is bound to the exact local Git revision '+targetSha+
      '. The recorded metadata identifies the frozen build, but the full assessed environment and scope still require accountable confirmation.',
      'A Git revision alone does not establish an approved deployment, operating environment, actual permissions or owner-authorised scope.',
      'identity_metadata_only');
  const preferDocs=collectors.includes('policy_and_documentation')&&
    !collectors.includes('source_and_configuration');
  const terms=patternsFor(requirement,preferDocs);
  if(!terms.length)return gap('No sufficiently specific source-search terms were derived from this criterion. Review the existing metadata and obtain criterion-specific evidence.',
    'No conclusion about the presence or absence of the control is supported by this preparation.','no_search_terms');
  const search=runGit(repositoryPath,['grep','-n','-I','-i','-E','-z','-m','6','--no-color',
    '-e',terms.join('|'),targetSha,'--',...PATHS]);
  exactHead(repositoryPath,targetSha);
  if(search.error||![0,1].includes(search.status))
    return gap('ARL could not complete the bounded frozen-source discovery for this criterion. The existing evidence candidate remains unchanged.',
      'The search was unavailable or exceeded a resource bound; source coverage and enforcement remain unverified.',
      'discovery_incomplete');
  const patterns=terms.map(x=>new RegExp(x,'i'));
  const matches=[];
  for(const record of search.stdout.split('\n')){
    const [location,n,...rest]=record.split('\0');
    if(!location?.startsWith(targetSha+':')||!n||!rest.length)continue;
    const file=location.slice(41),line=Number(n),body=rest.join('\0');
    if(!SAFE_PATH.test(file)||file.startsWith('/')||file.split('/').some(x=>!x||x==='.'||x==='..')||
       privatePath(file)||!Number.isSafeInteger(line)||line<1||line>199980||secretLike(body))continue;
    const signals=[...new Set(patterns.flatMap(pattern=>{
      const match=pattern.exec(body);
      return match?[match[0]]:[];
    }))].slice(0,6);
    if(!signals.length)continue;
    const source=CODE_EXT.test(file);
    const testPath=/(?:^|\/)(?:tests?|fixtures?|examples?|benchmarks?)(?:\/|$)|(?:^|\/)test_[^/]+|\.test\./i.test(file);
    const pathMatches=patterns.filter(x=>x.test(file)).length;
    const score=signals.length*3+pathMatches*4+(patterns[0].test(body)?8:0)
      +(preferDocs?!source?7:0:source?9:0)
      +(preferDocs?0:/\b(?:def|class|function|async|raise|return|if)\b/.test(body)?3:0)
      -(testPath?12:0);
    matches.push({file,line,signals,score});
  }
  matches.sort((a,b)=>b.score-a.score||a.file.localeCompare(b.file)||a.line-b.line);
  // A few exact excerpts only. The selected line is a search match, and
  // surrounding context is read from Git rather than from the working tree.
  const seen=new Set();
  for(const match of matches.slice(0,24)){
    const key=match.file+':'+match.line;
    if(seen.has(key))continue;
    seen.add(key);
    const first=Math.max(1,match.line-4);
    let last=match.line+8,excerpt;
    try{excerpt=readExcerpt(repositoryPath,targetSha,match.file,first,last);}
    catch{
      last=match.line;
      try{excerpt=readExcerpt(repositoryPath,targetSha,match.file,first,last);}
      catch{continue;}
    }
    if(!excerpt?.preview_excerpt||secretLike(excerpt.preview_excerpt)||
       !relevantSignals(requirement,excerpt.preview_excerpt,preferDocs,match.signals))continue;
    exactHead(repositoryPath,targetSha);
    const anchor=match.file+'#L'+first+'-L'+last;
    return {disposition:'static_observation',source_path:match.file,
      source_start_line:first,source_end_line:last,
      rationale:'The frozen source excerpt at '+anchor+
        ' contains these literal discovery indicators: '+match.signals.join(', ')+
        '. This identifies candidate material for the canonical requirement. Review the actual code and its callers; this observation does not establish enforcement.',
      limitations:'This is a proposed static observation from the exact frozen revision, not a replay of the original T04 projection or evidence of runtime enforcement. Relevant routes, deployment configuration, failure cases and accountable review remain unverified.',
      discovery_status:'source_anchor_prepared',source_reference:excerpt.source_reference,
      source_excerpt_sha256:excerpt.source_excerpt_sha256,preview_excerpt:excerpt.preview_excerpt};
  }
  exactHead(repositoryPath,targetSha);
  return gap('The bounded source search did not locate a sufficiently relevant, displayable excerpt for this exact criterion. Generic keyword matches are not qualification evidence. The existing recorded metadata is retained; obtain relevant primary source or documentation before qualification.',
    'No absence, vulnerability or successful enforcement can be inferred. Search coverage is bounded; inaccessible or sensitive excerpts are not automatically displayed.',
    'no_suitable_anchor');
}
