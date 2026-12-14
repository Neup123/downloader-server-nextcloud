import {t} from './download-labels.mjs';
import {mountEntitlementPicker} from './entitlement-picker.mjs';
import {createBackgroundServicePanel} from './background-services.mjs';
import {createTelegramConnectionPanel} from './telegram-connection.mjs';
import {settingLabel} from './settings-field-labels.mjs';
import {renderCookieVault} from './cookie-vault';
import {reconcileSettingsPatch,mergePendingPatches,overlayPendingSettings} from './settings-reconcile.mjs';
import {extendFolderResults} from './folder-picker-pages.mjs';
import { CONTENT_ROUTES } from './content-routes.mjs';
/** Native Nextcloud Personal settings. Server binds all preferences to signed user. */
type Personal = {
  destination_folder:string;app_password_configured:boolean;
  destination_routes:Record<string,string>;
  destination_route_overrides:Record<string,string>;
  existing_file_behavior:'rename'|'skip';
  notify_finished:boolean;notify_failed:boolean;
  default_video_quality:string;default_audio_quality:string;
  engine_settings:Record<string,Record<string,unknown>>;
  header_indicator_visibility:'active'|'always';dropdown_content:'active'|'all';
};
type Folder={name:string;path:string};
type FolderList={path:string;folders:Folder[];offset:number;has_more:boolean};
type Oc={generateUrl:(path:string)=>string;requestToken?:string};
const oc=()=>(window as unknown as {OC?:Oc}).OC;
const apiRoot=()=>oc()!.generateUrl('/apps/app_api/proxy/downloader-server-nextcloud/user/api');
const element=<K extends keyof HTMLElementTagNameMap>(type:K,text=''):HTMLElementTagNameMap[K]=>{
  const node=document.createElement(type);node.textContent=text;return node;
};
async function api<T>(path:string,method='GET',payload?:unknown):Promise<T>{
  const response=await fetch(apiRoot()+path,{
    method,credentials:'same-origin',
    headers:{'OCS-APIRequest':'true',
      ...(oc()?.requestToken?{requesttoken:oc()!.requestToken!}:{}),
      ...(payload===undefined?{}:{'Content-Type':'application/json'})},
    ...(payload===undefined?{}:{body:JSON.stringify(payload)}),
  });
  const body=await response.json().catch(()=>null);
  if(!response.ok){
    const error=body as {detail?:string}|null;
    const fallback=method==='GET'&&path==='/settings'
      ? t('downloader_bridge', 'Could not load settings.')
      : t('downloader_bridge', 'Could not save settings.');
    throw Object.assign(new Error(error?.detail||fallback),{status:response.status});
  }
  return body as T;
}
async function adminApi<T>(path:string,method='GET',payload?:unknown):Promise<T>{
  const url=oc()!.generateUrl('/apps/app_api/proxy/downloader-server-nextcloud/admin/api'+path);
  const response=await fetch(url,{
    method,credentials:'same-origin',
    headers:{'OCS-APIRequest':'true',
      ...(oc()?.requestToken?{requesttoken:oc()!.requestToken!}:{}),
      ...(payload===undefined?{}:{'Content-Type':'application/json'})},
    ...(payload===undefined?{}:{body:JSON.stringify(payload)}),
  });
  if(!response.ok){
    // Only recognize the exact signed entitlement validator failure; do not
    // surface arbitrary upstream response details or secrets to the browser.
    const body=path==='/entitlements'&&method==='PUT'&&response.status===422
      ? await response.json().catch(()=>null):null;
    const unknownIdentity=typeof body?.detail==='string'&&/^Unknown Nextcloud (user|group) IDs: /.test(body.detail);
    throw Object.assign(new Error(t('downloader_bridge', 'Could not save settings.')),
      {status:response.status,unknownIdentity});
  }
  return response.json() as Promise<T>;
}
function adminServiceApi(engine:string,method='GET',payload?:unknown):Promise<unknown>{
  return adminApi('/engines/'+encodeURIComponent(engine)+'/settings',method,payload);
}
// Adapt the signed administrator inventory to the shared vault view. No
// credentials or synthetic size/status are supplied to the renderer.
async function providedApi<T>(path:string,method='GET',payload?:unknown):Promise<T>{
  if(path==='/cookies'&&method==='GET'){
    const rows=await adminApi<unknown>('/provided-cookies');
    if(!Array.isArray(rows)||rows.some(row=>!row||typeof row.hostname!=='string'||row.stored!==true))throw Error();
    return rows.map(row=>({filename:row.hostname+'.txt'})) as T;
  }
  const match=/^\/cookies\/([^/]+)\.txt$/.exec(path);
  if(!match||!['PUT','DELETE'].includes(method))throw Error();
  const hostname=decodeURIComponent(match[1]);
  const reply=await adminApi<{hostname:string;stored?:boolean;deleted?:boolean}>('/provided-cookies/'+encodeURIComponent(hostname),method,payload);
  if(reply.hostname!==hostname||(method==='PUT'?reply.stored:reply.deleted)!==true)throw Error();
  return reply as T;
}
const CSS=`
#downloader-settings-app .downloader-verification-panel{max-width:620px;margin:18px 0}
#downloader-settings-app .downloader-verification-panel [hidden],#downloader-settings-app .downloader-verification-panel[hidden]{display:none!important}
#downloader-settings-app .downloader-verification-panel summary{min-height:44px;padding:8px;box-sizing:border-box}
#downloader-settings-app .downloader-verification-panel input{width:min(100%,32ch);min-height:44px}
#downloader-settings-app .downloader-verification-panel button{min-height:44px;margin-inline-start:6px}
#downloader-settings-app .downloader-verification-panel a{text-decoration:underline}

#downloader-settings-app{max-width:1020px;min-width:0;color:var(--color-main-text,#222)}
#downloader-settings-app .downloader-setting-title{margin-bottom:4px;font-size:22px}
#downloader-settings-app .downloader-settings-help{color:var(--color-text-maxcontrast,#666);margin:0 0 14px}
#downloader-settings-app .downloader-save-status{display:flex;align-items:center;gap:10px;flex-wrap:wrap;min-height:26px;color:var(--color-text-maxcontrast,#666);font-size:13px;margin-bottom:14px}
#downloader-settings-app .downloader-settings-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:16px;align-items:start}
#downloader-settings-app .downloader-settings-card{min-width:0;padding:18px;border:1px solid var(--color-border,#ccc);border-radius:var(--border-radius-large,12px);background:var(--color-main-background,#fff)}
#downloader-settings-app .downloader-settings-card h3{font-size:17px;margin:0 0 10px}
#downloader-settings-app .downloader-settings-card p{font-size:13px;line-height:1.5;color:var(--color-text-maxcontrast,#666);margin:8px 0 14px}
#downloader-settings-app label{display:grid;gap:6px;margin-bottom:12px;font-weight:600;font-size:13px}
#downloader-settings-app :is(input,select,textarea){width:100%;min-width:0;box-sizing:border-box;padding:8px;border:1px solid var(--color-border,#bbb);border-radius:8px;background:var(--color-main-background,#fff);color:var(--color-main-text,#222)}
#downloader-settings-app input[type=checkbox]{width:20px;height:20px}
#downloader-settings-app .downloader-check{display:flex;align-items:center;gap:9px;font-weight:400}
#downloader-settings-app button{cursor:pointer;border:1px solid var(--color-border,#aaa);border-radius:8px;background:var(--color-main-background,#fff);color:inherit;padding:8px 12px;min-height:38px}
#downloader-settings-app button.primary{background:var(--color-primary,#377bd1);color:var(--color-primary-text,#fff)}
#downloader-settings-app button:disabled{opacity:.6;cursor:default}
#downloader-settings-app .downloader-settings-card.downloader-routing-card{grid-column:1/-1;justify-self:start;width:max-content;max-width:100%;box-sizing:border-box}
#downloader-settings-app .downloader-routing-list{display:grid;grid-template-columns:max-content max-content max-content;gap:7px 10px;align-items:center;width:max-content;max-width:100%}
#downloader-settings-app .downloader-route-item{display:contents}
#downloader-settings-app .downloader-route-label{margin:0;font-weight:600;font-size:13px}
#downloader-settings-app input.downloader-route-field{width:auto;min-width:0;max-width:min(56ch,100%);padding:6px 8px}
#downloader-settings-app .downloader-route-controls{display:flex;align-items:center;gap:4px}
#downloader-settings-app button.downloader-folder-action{width:32px;min-width:32px;height:32px;min-height:32px;padding:5px;display:inline-flex;align-items:center;justify-content:center}
#downloader-settings-app .downloader-folder-action svg{width:18px;height:18px}
#downloader-settings-app .downloader-route-error{grid-column:2/-1;color:var(--color-error,#c0392b);font-size:12px;margin:0}
@media(max-width:640px){
  #downloader-settings-app .downloader-routing-list{grid-template-columns:minmax(0,1fr) max-content;width:100%}
  #downloader-settings-app .downloader-route-label{grid-column:1/-1;margin-top:6px}
  #downloader-settings-app input.downloader-route-field{max-width:100%}
  #downloader-settings-app .downloader-route-error{grid-column:1/-1}
}
#downloader-settings-app .downloader-picker{padding:10px;border:1px solid var(--color-border,#bbb);border-radius:9px;margin:12px 0;max-height:320px;overflow-y:auto}
#downloader-settings-app .downloader-picker li{list-style:none;display:flex;gap:8px;align-items:center;justify-content:space-between;padding:3px 0;border-bottom:1px solid var(--color-border,#ccc)}
#downloader-settings-app .downloader-picker li button{height:26px;min-height:26px;padding:2px 7px;line-height:1.2}
#downloader-settings-app .downloader-picker ul{padding:0;margin:8px 0}
#downloader-settings-app .downloader-picker-buttons{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0}
#downloader-settings-app .downloader-advanced{margin-top:16px;padding:16px;border:1px solid var(--color-border,#ccc);border-radius:10px}
#downloader-settings-app .downloader-advanced summary{font-weight:600;cursor:pointer}
#downloader-settings-app .downloader-service-panel{margin:18px 0;padding:16px;border:1px solid var(--color-border,#ccc);border-radius:10px}
#downloader-settings-app .downloader-service-panel[hidden]{display:none}
#downloader-settings-app .downloader-telegram-panel{margin:18px 0;padding:16px;border:1px solid var(--color-border,#ccc);border-radius:10px;max-width:620px}
#downloader-settings-app .downloader-telegram-panel[hidden],#downloader-settings-app .downloader-telegram-panel [hidden]{display:none!important}
#downloader-settings-app .downloader-telegram-panel label{display:flex;align-items:center;justify-content:space-between;gap:12px;max-width:450px}
#downloader-settings-app .downloader-telegram-panel input{width: min(100%, 28ch);min-height:44px}
#downloader-settings-app .downloader-telegram-panel button{min-height:44px;margin-inline-end:6px}
#downloader-settings-app .downloader-telegram-panel a{text-decoration:underline}
#downloader-settings-app .downloader-telegram-panel a:focus-visible{outline:3px solid var(--color-primary,#377bd1)}
@media(max-width:480px){#downloader-settings-app .downloader-telegram-panel label{display:grid;justify-content:stretch;gap:4px}#downloader-settings-app .downloader-telegram-panel input{width:100%}}
#downloader-settings-app .downloader-service-group{min-width:0;margin:12px 0;padding:12px;border:1px solid var(--color-border,#ccc);border-radius:8px}
#downloader-settings-app .downloader-service-group legend{font-weight:600;padding:0 4px}
#downloader-settings-app .downloader-service-modes{display:flex;flex-wrap:wrap;gap:4px}
#downloader-settings-app .downloader-service-modes button[aria-pressed=true]{background:var(--color-primary,#377bd1);color:var(--color-primary-text,#fff);font-weight:600}
#downloader-settings-app .downloader-vault{margin:18px 0;padding:16px 0;border-bottom:1px solid var(--color-border,#ccc)}
#downloader-settings-app .downloader-vault[hidden]{display:none}
#downloader-settings-app .downloader-vault-warning{font-size:13px}
#downloader-settings-app .downloader-vault-sites{display:flex;flex-direction:column;min-height:72px;max-height:240px;overflow-y:auto;border:1px solid var(--color-border,#ccc);border-radius:8px}
#downloader-settings-app .downloader-vault-sites>p{padding:12px;margin:0}
#downloader-settings-app .downloader-vault-site{display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;min-height:42px;padding:8px 12px;border:0;border-bottom:1px solid var(--color-border,#ccc);border-radius:0;text-align:start;background:var(--color-main-background,transparent);color:var(--color-main-text,inherit);cursor:pointer}
#downloader-settings-app .downloader-vault-site:last-child{border-bottom:0}
#downloader-settings-app .downloader-vault-site.is-selected{background:var(--color-primary-element-light,var(--color-background-hover,var(--color-border,#ccc)))}
#downloader-settings-app .downloader-vault-site-name{font-weight:600;overflow-wrap:anywhere}
#downloader-settings-app .downloader-vault-site-status{font-size:13px;text-align:end}
#downloader-settings-app .downloader-vault-toolbar{display:flex;align-items:center;justify-content:space-between;margin-top:4px}
#downloader-settings-app .downloader-vault-toolbar-group{display:flex;gap:4px}
#downloader-settings-app .downloader-vault-action{min-width:32px;min-height:32px;padding:4px 8px}
#downloader-settings-app .downloader-vault-reset{display:block;width:100%;margin:8px 0 12px}
#downloader-settings-app select.downloader-header-select{width:max-content;max-width:100%;align-self:start}
#downloader-settings-app :is(button,input,select,summary):focus-visible{outline:3px solid var(--color-primary,#377bd1);outline-offset:2px}
`;
// Icons are fixed SVG markup (never interpolated from user-provided folder names).
const FOLDER_SEARCH_ICON='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 12V7a2 2 0 0 0-2-2h-7L9 3H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h7"/><circle cx="17" cy="17" r="3"/><path d="m19.3 19.3 2.2 2.2"/></svg>';
const RESET_ICON='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-2"/></svg>';
function folderAction(name:'Choose folder'|'Use default'){
  const button=element('button');button.type='button';
  button.className='downloader-folder-action';
  const tooltip=name==='Choose folder'?t('downloader_bridge', 'Choose folder'):t('downloader_bridge', 'Use default');
  button.title=tooltip;button.setAttribute('aria-label',tooltip);
  button.innerHTML=name==='Choose folder'?FOLDER_SEARCH_ICON:RESET_ICON;
  return button;
}
function sizeFolderField(field:HTMLInputElement){
  // Input's intrinsic size tracks its content, capped for very long paths.
  field.size=Math.max(1,Math.min(56,field.value.length+1));
}
function start() {
  const adminRoot=document.getElementById('downloader-admin-entitlements');
  if(adminRoot){mountEntitlementPicker(adminRoot,adminApi);return;}
  const root=document.getElementById('downloader-settings-app');
  if(!root)return;
  document.head.append(Object.assign(element('style'),{textContent:CSS}));
  root.replaceChildren();
  const title=element('h2',t('downloader_bridge', 'Downloader settings'));title.className='downloader-setting-title';
  const intro=element('p',t('downloader_bridge', 'These preferences apply only to your own downloads and Files.'));
  intro.className='downloader-settings-help';
  const status=element('p',t('downloader_bridge', 'Loading your settings…'));status.className='downloader-save-status';
  status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const retry=element('button',t('downloader_bridge', 'Retry saving'));retry.hidden=true;retry.type='button';
  status.append(retry);
  const cards=element('div');cards.className='downloader-settings-grid';
  root.append(title,intro,status,cards);
  let personal:Personal|null=null;
  let dirty:Record<string,unknown>={};
  let saving=false;
  let timer:number|undefined;
  let needsReconciliation=false;
  let cookieAnchorVisited=false;
  const services=createBackgroundServicePanel(document,adminServiceApi);
  const personalTelegram=createTelegramConnectionPanel(document,(action:string,payload:unknown)=>api('/telegram/connection/'+action,'POST',payload),{secure:window.isSecureContext});
  const adminTelegram=createTelegramConnectionPanel(document,(action:string,payload:unknown)=>adminApi('/telegram/connection/'+action,'POST',payload),{admin:true,secure:window.isSecureContext});
  // Shared signed configuration UI: unknown -> absent/present only through readback.
  // A mutation never retries automatically; the existing gateway owns persistence.
  function verificationPanel(admin:boolean){
    const tr=(s:string)=>t('downloader_bridge',s);
    const request=(action:string,payload:unknown={})=>(admin?adminApi:api)<{configured:boolean}>('/verification/connection/'+action,'POST',payload);
    const panel=element('section');panel.id=admin?'downloader-verification-admin':'downloader-verification-personal';panel.className='downloader-verification-panel';panel.hidden=true;
    const free=element('fieldset');free.className='downloader-service-group';
    free.append(element('legend',tr('Free · Built-in verification')),element('p',tr('Local solver (ddddocr): runs only while solving, when available. No background service.')));
    const paid=element('fieldset');paid.className='downloader-service-group';
    const portal=element('a','2Captcha ↗');portal.href='https://2captcha.com/enterpage';portal.target='_blank';portal.rel='noopener noreferrer';
    const heading=element('p');heading.append(portal,document.createTextNode(' — '+tr('External paid service: the provider bills the account owner per solved challenge.')));
    const details=element('details');const summary=element('summary',tr('Set up API key'));details.append(summary);
    const scope=element('p',tr(admin?'Your shared key may incur charges for users without their own key; their own key takes priority.':'Your own key takes priority for your downloads.'));
    const form=element('form');form.autocomplete='off';
    const key=element('input');key.type='password';key.autocomplete='off';key.required=true;key.minLength=8;key.maxLength=256;
    const label=element('label',tr('API key'));label.append(key);
    const saveKey=element('button',tr('Save key'));saveKey.type='submit';saveKey.className='primary';
    form.append(element('p',tr('Optional: copy your API key from the provider dashboard. Intended order when available: local solver, paid service if configured, then manual verification. Manual verification remains available.')),label,saveKey);
    const saved=element('div');const remove=element('button',tr('Remove key'));remove.type='button';
    saved.append(element('span',tr('Key saved')+' · ••••••••'),remove);
    const feedback=element('p');feedback.setAttribute('role','status');
    const retry=element('button',tr('Check saved key'));retry.type='button';
    details.append(scope,form,saved,element('p',tr('Saving a key does not verify a provider connection.')),feedback,retry);
    paid.append(element('legend',tr('Optional · Paid service')),heading,details);
    panel.append(element('h3',tr(admin?'Provide verification for all users':'Enable with caution')),free,paid);
    let configured:boolean|null=null,busy=false,authorized=!admin;
    const secure=window.isSecureContext;
    function render(){
      panel.hidden=!authorized;
      feedback.hidden=false;
      summary.textContent=tr(configured===true?'Manage saved key':configured===false?'Set up API key':'Check saved key');
      form.hidden=configured!==false||!secure;saved.hidden=configured!==true;
      retry.hidden=configured!==null;retry.disabled=busy;
      key.disabled=saveKey.disabled=remove.disabled=busy||!secure;
    }
    async function read(){
      try{
        const reply=await request('status');
        if(typeof reply?.configured!=='boolean')throw Error();
        configured=reply.configured;authorized=true;return true;
      }catch(error){
        configured=null;
        if(admin&&[401,403,404].includes((error as {status?:number})?.status??0))authorized=false;
        return false;
      }
    }
    async function refresh(){
      if(busy)return;busy=true;render();
      try{
        const ok=await read();
        feedback.textContent=tr(!ok?'Could not verify the saved key. Check again before retrying.':!secure?'Use a secure browser connection to manage keys.':'');
      }finally{busy=false;render();}
    }
    async function mutate(action:'store'|'disconnect',payload:Record<string,string>){
      if(busy||!authorized||!secure||configured!==(action==='disconnect'))return;
      busy=true;key.value='';render();
      try{
        let accepted=false;
        try{const reply=await request(action,payload);accepted=reply?.configured===(action==='store');}
        catch{/* Never expose request or provider diagnostics. */}
        finally{delete payload.api_key;}
        const verified=await read();
        feedback.textContent=tr(verified&&accepted&&configured===(action==='store')
          ?action==='store'?'Key saved':'Key removed'
          :'Could not confirm the action. Check the current saved key before retrying.');
      }finally{busy=false;render();if(authorized&&details.open&&secure)(configured===true?remove:configured===false?key:retry).focus();}
    }
    form.addEventListener('submit',event=>{
      event.preventDefault();
      if(!/^[!-~]{8,256}$/.test(key.value)){key.value='';feedback.textContent=tr('Invalid API key.');return;}
      void mutate('store',{api_key:key.value});
    });
    remove.addEventListener('click',()=>{void mutate('disconnect',{});});
    retry.addEventListener('click',()=>{void refresh();});
    details.addEventListener('toggle',()=>{if(!details.open)key.value='';});
    render();return {element:panel,refresh};
  }
  const personalVerification=verificationPanel(false);
  const adminVerification=verificationPanel(true);
  let personalTelegramLoaded=false;
  let currentAdvanced:HTMLDetailsElement|null=null;
  const serviceTimer=window.setInterval(()=>{
    if(!root.isConnected){window.clearInterval(serviceTimer);return;}
    if(currentAdvanced?.open&&!document.hidden)void services.refresh();
  },5000);

  async function save(){
    window.clearTimeout(timer);
    if(saving||!Object.keys(dirty).length)return;
    const patch=dirty;dirty={};saving=true;
    status.firstChild!.textContent=t('downloader_bridge', 'Saving changes…');retry.hidden=true;
    try {
      const updated=await api<Personal>('/settings','PUT',patch);
      // Keep the latest locally-selected fields; an in-flight request must
      // never overwrite changes made since the request started.
      personal={...updated,...dirty} as Personal;
      status.firstChild!.textContent=Object.keys(dirty).length
        ? t('downloader_bridge', 'Saving your latest changes…') : t('downloader_bridge', 'Saved ✓ Changes apply to new downloads.');
    }catch(error){
      const reason=error instanceof Error?error.message:t('downloader_bridge', 'Could not save settings.');
      try{
        const saved=await api<Personal>('/settings');
        const outcome=reconcileSettingsPatch(patch,saved);
        dirty=mergePendingPatches(outcome.remaining,dirty);
        setup(overlayPendingSettings(saved,dirty) as Personal);
        const report=[
          outcome.applied.length?t('downloader_bridge', 'Applied: {fields}', {fields:outcome.applied.map(settingLabel).join(', ')}):t('downloader_bridge', 'No requested values were applied'),
          outcome.pending.length?t('downloader_bridge', 'Not saved: {fields}', {fields:outcome.pending.map(settingLabel).join(', ')}):'',
          outcome.unverified.length?t('downloader_bridge', 'Cannot verify: {fields}', {fields:outcome.unverified.map(settingLabel).join(', ')}):'',
        ].filter(Boolean).join('. ');
        status.firstChild!.textContent=reason+' '+report+'.';
        retry.hidden=!Object.keys(dirty).length;
      }catch{
        // Never blindly replay a possibly-partial write until GET succeeds.
        dirty=mergePendingPatches(patch,dirty);
        needsReconciliation=true;
        status.firstChild!.textContent=reason+' '+t('downloader_bridge', 'Could not verify saved settings; retry will check first.');
        retry.hidden=false;
      }
    }finally{
      saving=false;
      if(Object.keys(dirty).length && retry.hidden){
        timer=window.setTimeout(()=>{void save();},450);
      }
    }
  }
  retry.addEventListener('click',()=>{
    retry.hidden=true;
    void (async()=>{
      if(needsReconciliation){
        try{
          const saved=await api<Personal>('/settings');
          const outcome=reconcileSettingsPatch(dirty,saved);
          dirty=outcome.remaining;
          setup(overlayPendingSettings(saved,dirty) as Personal);
          needsReconciliation=false;
          if(!Object.keys(dirty).length){
            status.firstChild!.textContent=t('downloader_bridge', 'Settings verified. All requested values are already saved.');
            return;
          }
        }catch{
          status.firstChild!.textContent=t('downloader_bridge', 'Could not verify saved settings. Try again when Nextcloud is available.');
          retry.hidden=false;return;
        }
      }
      await save();
    })();
  });
  function changed(key:string,value:unknown){
    if(key==='destination_routes' && typeof value==='object' && value!==null){
      const before=dirty[key] as Record<string,unknown>|undefined;
      dirty[key]={...(before||{}),...(value as Record<string,unknown>)};
    }else dirty[key]=value;
    if(personal)(personal as unknown as Record<string,unknown>)[key]=value;
    status.firstChild!.textContent=t('downloader_bridge', 'Changes will save automatically…');
    retry.hidden=true;
    window.clearTimeout(timer);
    timer=window.setTimeout(()=>{void save();},450);
  }
  function card(heading:string,description:string){
    const box=element('section');box.className='downloader-settings-card';
    box.append(element('h3',heading),element('p',description));cards.append(box);return box;
  }
  function label(name:string,control:HTMLElement){
    const holder=element('label',name);holder.append(control);return holder;
  }
  function setup(data:Personal){
    personal=data;
    cards.replaceChildren();
    root.querySelector(':scope > .downloader-advanced')?.remove();
    const routes=card(t('downloader_bridge', 'Destination routing by content type'),
      t('downloader_bridge', 'Files not routed by type use the default folder. Starting in a specific folder takes precedence.'));
    routes.classList.add('downloader-routing-card');
    const list=element('div');list.className='downloader-routing-list';
    routes.append(list);
    const picker=element('div');picker.className='downloader-picker';picker.hidden=true;
    routes.append(picker);

    const routeSubfolders:Record<string,string>=Object.fromEntries(
      CONTENT_ROUTES.map(route=>[route.id,route.subfolder]));
    const routeLabels:Record<string,string>={
      video:t('downloader_bridge', 'Video folder'),audio:t('downloader_bridge', 'Audio folder'),
      images:t('downloader_bridge', 'Images / galleries folder'),manga:t('downloader_bridge', 'Manga / comics folder'),
      direct:t('downloader_bridge', 'Direct files folder'),torrent:t('downloader_bridge', 'Torrents folder'),
    };
    const customRoutes=new Set(Object.keys(data.destination_route_overrides||{}));
    const routeFields:Record<string,HTMLInputElement>={};
    function routeRow(id:string,name:string,field:HTMLInputElement,
      choose:()=>void,reset:()=>void){
      const group=element('div');group.className='downloader-route-item';
      const title=element('label',name);title.className='downloader-route-label';
      title.htmlFor=id;field.id=id;field.classList.add('downloader-route-field');
      sizeFolderField(field);
      const actions=element('div');actions.className='downloader-route-controls';
      const browse=folderAction('Choose folder');
      const clear=folderAction('Use default');
      browse.addEventListener('click',choose);
      clear.addEventListener('click',reset);
      actions.append(browse,clear);group.append(title,field,actions);list.append(group);
      return group;
    }
    const folder=element('input');folder.readOnly=true;
    folder.value=data.destination_folder||t('downloader_bridge', '(Files root)');
    function setDefaultFolder(path:string){
      folder.value=path||t('downloader_bridge', '(Files root)');
      sizeFolderField(folder);
      data.destination_folder=path;
      changed('destination_folder',path);
      // Implicit routes follow the new base; explicitly configured routes never do.
      for(const [kind,sub] of Object.entries(routeSubfolders)){
        if(customRoutes.has(kind))continue;
        const next=[path,sub].filter(Boolean).join('/');
        if(routeFields[kind]){
          routeFields[kind].value=next;
          sizeFolderField(routeFields[kind]);
        }
        data.destination_routes={...data.destination_routes,[kind]:next};
      }
    }
    let onFolderChosen=(path:string)=>setDefaultFolder(path);
    let pickerGeneration=0;
    let listedFolders:Folder[]=[];
    let folderList:HTMLUListElement|null=null;
    let moreButton:HTMLButtonElement|null=null;

    async function openFolder(path:string,offset=0,append=false){
      const token=append?pickerGeneration:++pickerGeneration;
      picker.hidden=false;
      if(!append){
        picker.replaceChildren(element('p',t('downloader_bridge', 'Loading folders…')));
        listedFolders=[];folderList=null;moreButton=null;
      }else if(moreButton){
        moreButton.disabled=true;
        moreButton.textContent=t('downloader_bridge', 'Loading more folders…');
      }
      try {
        const params=new URLSearchParams({path,offset:String(offset)});
        const page=await api<FolderList>('/folders?'+params);
        if(token!==pickerGeneration)return;
        const previousCount=listedFolders.length;
        listedFolders=extendFolderResults(listedFolders,page,path,offset,append);
        if(!append){
          picker.replaceChildren(element('strong',t('downloader_bridge', 'Current folder: /{path}', {path:page.path})));
          const buttons=element('div');buttons.className='downloader-picker-buttons';
          const parent=element('button',t('downloader_bridge', 'Parent folder')), choose=element('button',t('downloader_bridge', 'Use this folder'));
          parent.disabled=!page.path;choose.className='primary';
          parent.addEventListener('click',()=>{
            void openFolder(page.path.split('/').slice(0,-1).join('/'));
          });
          choose.addEventListener('click',()=>{
            onFolderChosen(page.path);
            picker.hidden=true;
          });
          buttons.append(parent,choose);picker.append(buttons);
          folderList=element('ul');picker.append(folderList);
        }
        for(const entry of listedFolders.slice(previousCount)){
          const li=element('li');li.append(element('span','📁 '+entry.name));
          const open=element('button',t('downloader_bridge', 'Open'));open.type='button';
          open.addEventListener('click',()=>{void openFolder(entry.path);});
          li.append(open);folderList!.append(li);
        }
        moreButton?.remove();moreButton=null;
        if(page.has_more){
          moreButton=element('button',t('downloader_bridge', 'More folders'));
          moreButton.addEventListener('click',()=>{void openFolder(page.path,page.offset+100,true);});
          picker.append(moreButton);
        }
      }catch(error){
        if(token!==pickerGeneration)return;
        if(append && moreButton){
          moreButton.disabled=false;
          moreButton.textContent=t('downloader_bridge', 'Retry loading more folders');
        }else{
          picker.replaceChildren(element('p',error instanceof Error?error.message:t('downloader_bridge', 'Unable to browse Files.')));
        }
      }
    }
    // The default base folder is the first row of this same routing list.
    routeRow('downloader-route-default',t('downloader_bridge', 'Default Files folder'),folder,()=>{
      if(!picker.hidden){picker.hidden=true;return;}
      onFolderChosen=setDefaultFolder;
      void openFolder(data.destination_folder||'');
    },()=>{
      picker.hidden=true;
      setDefaultFolder('Downloads');
    });
    for(const [kind,subfolder] of Object.entries(routeSubfolders)){
      const field=element('input');
      field.value=data.destination_routes?.[kind]||[data.destination_folder,subfolder].filter(Boolean).join('/');
      routeFields[kind]=field;
      let edited=0;
      const inlineError=element('p');
      inlineError.className='downloader-route-error';
      inlineError.setAttribute('role','alert');
      inlineError.hidden=true;
      const showError=(message:string)=>{
        inlineError.textContent=message;
        inlineError.hidden=!message;
      };
      field.addEventListener('input',()=>{
        edited++;
        sizeFolderField(field);
        showError('');
      });
      field.addEventListener('change',()=>{
        const revision=++edited;
        const typed=field.value;
        const path=typed.trim().replace(/^\/+|\/+$/g,'');
        void (async()=>{
          // Never revert the text: keep it visible if the path is invalid.
          if (!path || path.split('/').some(part=>!part||part==='.'||part==='..')
            || /[\\\u0000-\u001f]/.test(path) || path.length>512) {
            showError(t('downloader_bridge', 'Enter an existing folder path in your Files.'));
            return;
          }
          try {
            const page=await api<FolderList>('/folders?'+new URLSearchParams({path,offset:'0'}));
            if(revision!==edited)return;
            if(page.path!==path)throw new Error(t('downloader_bridge', 'Folder not found'));
            showError('');
            customRoutes.add(kind);
            data.destination_routes={...data.destination_routes,[kind]:path};
            changed('destination_routes',{[kind]:path});
          }catch{
            if(revision===edited)showError(t('downloader_bridge', 'Folder not found in your Files. Check the path or choose a folder.'));
          }
        })();
      });
      const group=routeRow('downloader-route-'+kind,routeLabels[kind],field,()=>{
        picker.hidden=true;
        onFolderChosen=(path)=>{
          edited++;
          showError('');
          field.value=path;
          sizeFolderField(field);
          customRoutes.add(kind);
          data.destination_routes={...data.destination_routes,[kind]:path};
          changed('destination_routes',{[kind]:path});
        };
        // The base Downloads folder may not exist on a brand-new account.
        void openFolder('');
      },()=>{
        picker.hidden=true;
        edited++;
        showError('');
        customRoutes.delete(kind);
        const next=[data.destination_folder,subfolder].filter(Boolean).join('/');
        field.value=next;
        sizeFolderField(field);
        data.destination_routes={...data.destination_routes,[kind]:next};
        changed('destination_routes',{[kind]:null});
      });
      group.append(inlineError);
    }

    const collisions=card(t('downloader_bridge', 'When a destination file already exists'),
      t('downloader_bridge', 'Never overwrite an existing file. Choose whether to rename the incoming file or skip it and notify you.'));
    const collisionChoice=element('select');
    for(const [value,text] of [
      ['rename',t('downloader_bridge', 'Rename the incoming file')],['skip',t('downloader_bridge', 'Skip the download')],
    ]){
      const option=element('option',text);option.value=value;collisionChoice.append(option);
    }
    collisionChoice.value=data.existing_file_behavior==='skip'?'skip':'rename';
    collisionChoice.addEventListener('change',()=>changed('existing_file_behavior',collisionChoice.value));
    collisions.append(label(t('downloader_bridge', 'Existing-file behaviour'),collisionChoice));

    const header=card(t('downloader_bridge', 'Header downloads'),
      t('downloader_bridge', 'Choose when the downloads arrow appears and which downloads its bubble shows.'));
    const visibility=element('select');visibility.className='downloader-header-select';
    for(const [value,txt] of [['active',t('downloader_bridge', 'Only while downloading (default)')],['always',t('downloader_bridge', 'Always show the arrow')]]){
      const option=element('option',txt);option.value=value;visibility.append(option);
    }
    visibility.value=data.header_indicator_visibility||'active';
    visibility.addEventListener('change',()=>changed('header_indicator_visibility',visibility.value));
    const content=element('select');content.className='downloader-header-select';
    for(const [value,txt] of [['active',t('downloader_bridge', 'Active downloads only (default)')],['all',t('downloader_bridge', 'Active first, then finished')]]){
      const option=element('option',txt);option.value=value;content.append(option);
    }
    content.value=data.dropdown_content||'active';
    content.addEventListener('change',()=>changed('dropdown_content',content.value));
    header.append(label(t('downloader_bridge', 'Header indicator visibility'),visibility),label(t('downloader_bridge', 'Dropdown content'),content));

    const qualityDefaults=card(t('downloader_bridge', 'Default download quality'),
      t('downloader_bridge', 'New Download into my Files dialogs start with these preferences. You can change quality for each download.'));
    function qualityPreference(
      field:'default_video_quality'|'default_audio_quality',heading:string,
      choices:Array<[string,string]>,fallback:string
    ){
      const input=element('select');
      for(const [value,display] of choices){
        const option=element('option',display);option.value=value;input.append(option);
      }
      input.value=data[field]||fallback;
      input.addEventListener('change',()=>changed(field,input.value));
      qualityDefaults.append(label(heading,input));
    }
    qualityPreference('default_video_quality',t('downloader_bridge', 'Default video quality'),[
      ['best',t('downloader_bridge', 'Best available')],['1080',t('downloader_bridge', 'Up to 1080p')],['720',t('downloader_bridge', 'Up to 720p')],['480',t('downloader_bridge', 'Up to 480p')],
    ],'best');
    qualityPreference('default_audio_quality',t('downloader_bridge', 'Default audio quality'),[
      ['best',t('downloader_bridge', 'Best available')],['192',t('downloader_bridge', 'Up to 192 kbps')],['128',t('downloader_bridge', 'Up to 128 kbps')],['small',t('downloader_bridge', 'Smallest available')],
    ],'best');

    const files=card(t('downloader_bridge', 'Files connection'),
      t('downloader_bridge', 'Downloader uses a dedicated, securely stored Nextcloud Files password. Your Core service connection is handled by the installation.'));
    const connection=element('p',data.app_password_configured
      ? t('downloader_bridge', 'Configured ✓ A Files password is stored for your account.')
      : t('downloader_bridge', 'Not connected. Connect Files before starting a download.'));
    connection.setAttribute('role','status');files.append(connection);
    const connect=element('button',data.app_password_configured?t('downloader_bridge', 'Update Files connection'):t('downloader_bridge', 'Connect my Files'));
    const form=element('form');form.hidden=true;
    const password=element('input');password.type='password';password.autocomplete='new-password';
    password.placeholder=t('downloader_bridge', 'Nextcloud Files app password');
    const apply=element('button',t('downloader_bridge', 'Save Files connection'));apply.className='primary';apply.type='submit';
    const security=element('a',t('downloader_bridge', 'Create an app password in Nextcloud Security'));
    security.href=oc()!.generateUrl('/settings/user/security');
    form.append(label(t('downloader_bridge', 'Dedicated Files password'),password),security,apply);
    connect.addEventListener('click',()=>{form.hidden=!form.hidden;if(!form.hidden)password.focus();});
    form.addEventListener('submit',event=>{event.preventDefault();
      if(!password.value)return;
      apply.disabled=true;
      const secret=password.value;
      password.value='';
      void api<Personal>('/settings','PUT',{app_password:secret}).then(updated=>{
        personal={...personal,...updated};connection.textContent=t('downloader_bridge', 'Configured ✓ Your Files password was saved.');
        connect.textContent=t('downloader_bridge', 'Update Files connection');form.hidden=true;
      }).catch(async error=>{
        const reason=error instanceof Error?error.message:t('downloader_bridge', 'Could not connect Files.');
        try{
          const saved=await api<Personal>('/settings');
          personal={...personal,...saved};
          connect.textContent=saved.app_password_configured?t('downloader_bridge', 'Update Files connection'):t('downloader_bridge', 'Connect my Files');
          connection.textContent=reason+' '+(saved.app_password_configured
            ? t('downloader_bridge', 'A Files password is configured, but this update cannot be verified. Re-enter it to retry.')
            : t('downloader_bridge', 'No Files password is configured.'));
        }catch{
          connection.textContent=reason+' '+t('downloader_bridge', 'Could not verify the Files connection. Reload before trying again.');
        }
      }).finally(()=>{apply.disabled=false;});
    });
    files.append(connect,form);

    const notifications=card(t('downloader_bridge', 'Notifications'),
      t('downloader_bridge', 'Get a native Nextcloud notification when a download finishes or fails.'));
    function check(name:string,key:'notify_finished'|'notify_failed',value:boolean){
      const checkbox=element('input');checkbox.type='checkbox';checkbox.checked=value;
      checkbox.addEventListener('change',()=>changed(key,checkbox.checked));
      const holder=element('label',name);holder.className='downloader-check';holder.prepend(checkbox);
      notifications.append(holder);
    }
    check(t('downloader_bridge', 'Notify me when a download finishes'),'notify_finished',data.notify_finished!==false);
    check(t('downloader_bridge', 'Notify me if a download fails'),'notify_failed',data.notify_failed!==false);

    const advanced=element('details');advanced.className='downloader-advanced';
    const toggle=element('summary',t('downloader_bridge', 'Advanced — technical engine settings'));
    const explanation=element('p',t('downloader_bridge', 'JSON options are for administrators and experienced users only.'));
    const json=element('textarea');json.rows=6;
    json.value=JSON.stringify(data.engine_settings||{},null,2);
    const saveJson=element('button',t('downloader_bridge', 'Save advanced settings'));
    saveJson.type='button';
    saveJson.addEventListener('click',()=>{
      try {
        const value=JSON.parse(json.value);
        if(!value||typeof value!=='object'||Array.isArray(value))throw Error();
        changed('engine_settings',value);
      }catch{
        status.firstChild!.textContent=t('downloader_bridge', 'Engine settings must be a JSON object.');
        retry.hidden=true;
      }
    });
    const provisionHost=element('div');
    advanced.append(toggle,services.element,personalVerification.element,adminVerification.element,provisionHost,personalTelegram.element,adminTelegram.element);
    currentAdvanced=advanced;
    let providedMounted=false;
    advanced.addEventListener('toggle',()=>{
      if(!advanced.open)return;
      void services.refresh();
      if(!personalTelegramLoaded){personalTelegramLoaded=true;void personalTelegram.refresh();}
      void adminTelegram.refresh();
      void personalVerification.refresh();
      void adminVerification.refresh();
      if(!providedMounted){providedMounted=true;renderCookieVault(provisionHost,providedApi,null,true);}
    });
    const targetSite = window.location.hash === '#downloader-site-cookies'
      ? new URLSearchParams(window.location.search).get('cookie_site') : null;
    renderCookieVault(advanced,api,targetSite);
    advanced.append(explanation,label(t('downloader_bridge', 'Engine settings JSON'),json),saveJson);
    root.append(advanced);
    if (window.location.hash === '#downloader-telegram-personal') {
      advanced.open=true;
      window.requestAnimationFrame(()=>personalTelegram.element.scrollIntoView({block:'start'}));
    }
    if (window.location.hash === '#downloader-site-cookies') {
      advanced.open = true;
      if (!cookieAnchorVisited) {
        cookieAnchorVisited = true;
        window.requestAnimationFrame(() => advanced.querySelector('#downloader-site-cookies')?.scrollIntoView({block:'start'}));
      }
    }
  }
  async function reload(){
    try{
      const data=await api<Personal>('/settings');
      setup(data);
      status.firstChild!.textContent=t('downloader_bridge', 'All changes save automatically.');
    }catch(error){
      status.firstChild!.textContent=error instanceof Error?error.message:t('downloader_bridge', 'Could not load settings.');
    }
  }
  void reload();
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});
else start();
