import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
const source=fs.readFileSync(new URL('../site/analytics.js',import.meta.url),'utf8');
function verify(source,assert){
  const key='arl_analytics_consent_v1',disabled='ga-disable-G-T1V035EGTB';
  function mock(initial){
    const map=new Map();
    if(initial)map.set(key,JSON.stringify({value:initial,expires:Date.now()+86400000}));
    const el=()=>({hidden:true,attrs:{},handlers:{},setAttribute(k,v){this.attrs[k]=v},addEventListener(k,fn){this.handlers[k]=fn},click(){this.handlers.click?.()},remove(){this.removed=true}});
    const nodes=Object.fromEntries(['analytics-consent','analytics-settings','analytics-accept','analytics-reject','analytics-message'].map(k=>[k,el()]));
    const tags=[],download=el(),cookies=[],handlers={};
    const w={localStorage:{getItem:k=>map.get(k)||null,setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)},location:{origin:'https://agentrisklayer.com',pathname:'/guardian.html',hostname:'agentrisklayer.com'},URL:class {constructor(){this.protocol='https:';this.origin='https://example.org'}},console:{warn(){}},addEventListener:(k,fn)=>{handlers[k]=fn}};
    const d={getElementById:k=>nodes[k],head:{appendChild:t=>tags.push(t)},createElement:el,querySelector:()=>download,addEventListener(){},referrer:'https://example.org/private?q=secret',set cookie(v){cookies.push(v)}};
    new Function('window','document',source)(w,d);
    const calls=()=>Array.from(w.dataLayer||[],a=>Array.from(a));
    return {w,tags,nodes,download,cookies,map,handlers,calls,accept:()=>nodes['analytics-accept'].click(),reject:()=>nodes['analytics-reject'].click(),events:()=>calls().filter(a=>a[0]==='event'),configs:()=>calls().filter(a=>a[0]==='config')};
  }
  let b=mock();
  assert(b.tags.length===0&&b.w[disabled]&&!b.w.gtag,'no tracking before consent');
  b.reject();b.w.arlAnalytics.recordLead();b.download.click();
  assert(b.tags.length===0&&b.events().length===0,'refusal blocks events');
  b.accept();
  assert(b.tags.length===1&&b.events().length===0&&b.configs().length===0,'wait for tag load');
  b.w.arlAnalytics.recordLead();b.tags[0].onload();
  assert(b.configs().length===1&&b.configs()[0][2].send_page_view===false,'one explicit configuration');
  assert(b.events().map(e=>e[1]).join(',')==='page_view,generate_lead','page view and queued lead');
  assert(b.events()[0][2].page_location==='https://agentrisklayer.com/guardian.html'&&b.events()[0][2].page_referrer==='https://example.org/','sanitised URLs');
  assert(b.calls()[0][1]==='default'&&b.calls()[0][2].analytics_storage==='denied'&&b.calls()[1][2].ad_storage==='denied','consent ordering, ads denied');
  b.download.click();b.accept();
  assert(b.tags.length===1&&b.events().length===3&&b.events()[2][1]==='guardian_download_click','download, no duplicate page view');
  b.reject();b.download.click();b.w.arlAnalytics.recordLead();
  assert(b.w[disabled]&&b.events().length===3&&b.cookies.length>0,'withdrawal');
  b.accept();assert(!b.w[disabled]&&b.events().length===3&&b.tags.length===1,'regrant no duplicate');
  b=mock('granted');assert(b.tags.length===1,'stored consent');
  b.tags[0].onerror();
  assert(b.w[disabled]&&b.nodes['analytics-settings'].attrs['data-analytics-state']==='failed'&&b.tags[0].removed,'load failure visible');
  b.accept();b.tags[1].onload();
  assert(b.configs().length===1&&b.events().length===1,'retry');
  b=mock();b.accept();b.w.arlAnalytics.recordLead();b.reject();b.tags[0].onload();
  assert(b.configs().length===0&&b.events().length===0&&b.w[disabled],'withdraw before load');
  b.accept();assert(b.events().map(e=>e[1]).join(',')==='page_view','no replay of withdrawn events');
  b=mock('denied');assert(b.tags.length===0,'stored refusal');
  b=mock('granted');b.tags[0].onload();b.map.set(key,JSON.stringify({value:'denied',expires:Date.now()+86400000}));b.handlers.storage({key});b.download.click();
  assert(b.w[disabled]&&b.events().length===1,'cross-tab withdrawal');
}
test('static analytics consent and tag loading',()=>verify(source,(v,n)=>assert.ok(v,n)));
