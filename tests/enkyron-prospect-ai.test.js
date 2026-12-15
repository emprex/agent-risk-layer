import test from 'node:test';
import assert from 'node:assert/strict';
import { qualifyProspect } from '../desktop/enkyron-prospect-ai.mjs';
const evidence=[{source:'https://example.com/',text:'Our AI platform supports customer success workflows.'}];
const valid={sector:'AI software',activity_summary:'Customer success software',review_rationale:'Independent agent security assessment could help evaluate tool permissions.',evidence_ids:[1]};
const respond=v=>async()=>({available:true,content:JSON.stringify(v)});
test('uses local client, bounded structured output and original source references',async()=>{
  const result=await qualifyProspect({evidence},async opts=>{
    assert.equal(opts.baseUrl,'http://127.0.0.1:11434');
    assert.equal(opts.model,'qwen3:4b-instruct');
    assert.equal(opts.jsonMode,true);
    assert.equal(opts.think,false);
    assert.match(opts.messages[0].content,/untrusted website data/);
    assert.deepEqual(JSON.parse(opts.messages[1].content).untrusted_public_evidence,[{id:1,...evidence[0]}]);
    assert.equal(opts.tools,undefined);
    return {available:true,content:JSON.stringify(valid)};
  });
  assert.equal(result.status,'ai_suggestion_not_verified');
  assert.equal(result.sector,valid.sector);
  assert.deepEqual(result.evidence,[{id:1,...evidence[0]}]);
});
test('rejects invented evidence, action fields, contact output and malformed results',async()=>{
  for(const v of [{...valid,evidence_ids:[2]},{...valid,evidence_ids:[1,1]},
    {...valid,evidence_ids:[]},{...valid,legal_name:'Invented Ltd'},
    {...valid,review_rationale:'Email buyer@example.com'},
    {...valid,sector:'x'.repeat(121)},{...valid,sector:'Bad\nvalue'},null]){
    assert.equal((await qualifyProspect({evidence},respond(v))).available,false);
  }
  assert.equal((await qualifyProspect({evidence},async()=>({available:true,content:'not JSON'}))).available,false);
});
test('fails without evidence or local model; never substitutes external service',async()=>{
  assert.equal((await qualifyProspect({evidence:[]},()=>assert.fail('must not call model'))).reason,'insufficient_evidence');
  assert.equal((await qualifyProspect({evidence},async()=>({available:false,reason:'ollama_timeout'}))).reason,'ollama_timeout');
  assert.equal((await qualifyProspect({evidence},respond({sector:'',activity_summary:'',review_rationale:'',evidence_ids:[]}))).reason,'insufficient_evidence');
  for(const input of [{evidence:[{source:'http://example.com',text:'Example'}]},
    {evidence:[{source:'https://example.com',text:'Contact test@example.com'}]},
    {evidence,send:true},{evidence:Array(9).fill(evidence[0])}]){
    await assert.rejects(()=>qualifyProspect(input,()=>assert.fail('must not call model')));
  }
});
