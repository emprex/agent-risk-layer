(function analytics(w,d){
  'use strict';
  const id='G-T1V035EGTB',key='arl_analytics_consent_v1',days=180,disabled='ga-disable-'+id;
  const panel=d.getElementById('analytics-consent'),settings=d.getElementById('analytics-settings'),accept=d.getElementById('analytics-accept'),reject=d.getElementById('analytics-reject'),message=d.getElementById('analytics-message');
  if(!panel||!settings||!accept||!reject||!message)return;
  let active=false,started=false;
  const denied={analytics_storage:'denied',ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied'};
  const granted={...denied,analytics_storage:'granted'};
  w[disabled]=true;
  function choice(){
    try{
      const saved=JSON.parse(w.localStorage.getItem(key)||'null');
      if(saved&&Number.isFinite(saved.expires)&&saved.expires>Date.now()&&['granted','denied'].includes(saved.value))return saved.value;
    }catch{}
    return null;
  }
  function save(value){
    try{
      w.localStorage.setItem(key,JSON.stringify({value,expires:Date.now()+days*86400000}));
      return choice()===value;
    }catch{return false;}
  }
  function show(visible){
    panel.hidden=!visible;
    settings.setAttribute('aria-expanded',String(visible));
  }
  function clearCookies(){
    for(const name of ['_ga','_ga_'+id.slice(2)]){
      d.cookie=name+'=; Max-Age=0; Path=/; Secure; SameSite=Lax';
      d.cookie=name+'=; Max-Age=0; Path=/; Domain='+w.location.hostname+'; Secure; SameSite=Lax';
    }
  }
  function stop(){
    w[disabled]=true;
    if(active){
      active=false;
      if(typeof w.gtag==='function')w.gtag('consent','update',denied);
    }
    clearCookies();
  }
  function pageReferrer(){
    try{
      const u=new w.URL(d.referrer);
      if(u.protocol==='http:'||u.protocol==='https:')return u.origin+'/';
    }catch{}
    return '';
  }
  function start(){
    if(active||choice()!=='granted')return;
    w[disabled]=false;
    active=true;
    if(started){w.gtag('consent','update',granted);return;}
    started=true;
    w.dataLayer=w.dataLayer||[];
    w.gtag=function(){w.dataLayer.push(arguments);};
    w.gtag('consent','default',denied);
    w.gtag('consent','update',granted);
    w.gtag('js',new Date());
    w.gtag('set','ads_data_redaction',true);
    w.gtag('set','url_passthrough',false);
    w.gtag('config',id,{
      allow_google_signals:false,allow_ad_personalization_signals:false,
      cookie_domain:'none',cookie_path:'/',cookie_expires:days*86400,cookie_update:false,
      page_location:w.location.origin+w.location.pathname,page_referrer:pageReferrer()
    });
    const tag=d.createElement('script');
    tag.async=true;
    tag.referrerPolicy='no-referrer';
    tag.src='https://www.googletagmanager.com/gtag/js?id='+id;
    d.head.appendChild(tag);
  }
  function event(name){
    if(active&&choice()==='granted'&&!w[disabled]&&typeof w.gtag==='function'){
      w.gtag('event',name,{send_to:id,page_location:w.location.origin+w.location.pathname});
    }
  }
  function apply(){
    const value=choice();
    if(value==='granted')start();
    else stop();
    show(value===null);
  }
  settings.hidden=false;
  settings.addEventListener('click',()=>{message.textContent='';show(panel.hidden);});
  accept.addEventListener('click',()=>{
    if(!save('granted')){
      stop();
      message.textContent='Analytics remains off because your preference could not be saved.';
      return;
    }
    start();
    show(false);
  });
  reject.addEventListener('click',()=>{
    const saved=save('denied');
    stop();
    if(!saved){
      try{w.localStorage.removeItem(key);}catch{}
      message.textContent='Analytics is off on this page, but your preference could not be saved.';
      return;
    }
    show(false);
  });
  w.addEventListener('storage',e=>{if(e.key===key||e.key===null)apply();});
  d.addEventListener('visibilitychange',()=>{if(d.visibilityState==='visible'&&choice()!=='granted'&&active)apply();});
  w.arlAnalytics=Object.freeze({recordLead:()=>event('generate_lead')});
  d.querySelector('[data-guardian-download]')?.addEventListener('click',()=>event('guardian_download_click'));
  apply();
})(window,document);
