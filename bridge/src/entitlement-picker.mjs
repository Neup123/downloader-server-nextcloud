import {t} from './download-labels.mjs';

const KEYS={user:'allowed_users',group:'allowed_groups'};
const split=value=>new Set(value.split(/[,\n\r]+/).map(x=>x.trim()).filter(Boolean));
const equal=(a,b)=>a.size===b.size&&[...a].every(x=>b.has(x));
const validId=x=>typeof x==='string'&&x.length>0&&x.length<=255&&x===x.trim()&&!/[,\n\r]/.test(x);
export function decodeGrants(value){
  if(!value||Object.values(KEYS).some(key=>typeof value[key]!=='string'))throw Error('Invalid grant response');
  return {user:split(value.allowed_users),group:split(value.allowed_groups)};
}
export function grantPatch(saved,draft){
  const patch={};
  for(const kind of Object.keys(KEYS)){
    if(!equal(saved[kind],draft[kind]))patch[KEYS[kind]]=[...draft[kind]].sort().join(',');
  }
  return patch;
}
const copy=value=>({user:new Set(value.user),group:new Set(value.group)});
const CSS=`
#downloader-admin-entitlements{max-width:740px;color:var(--color-main-text)}
#downloader-admin-entitlements fieldset{min-width:0;border:1px solid var(--color-border);border-radius:8px;padding:10px 14px;margin:12px 0}
#downloader-admin-entitlements legend{font-weight:600;padding:0 5px}
#downloader-admin-entitlements .dl-admin-chips{display:flex;flex-wrap:wrap;gap:6px}
#downloader-admin-entitlements .dl-admin-chips button{overflow-wrap:anywhere;max-width:100%;min-height:36px}
#downloader-admin-entitlements .dl-admin-search{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
#downloader-admin-entitlements input[type=search]{width:min(100%,30ch);min-height:40px}
#downloader-admin-entitlements .dl-admin-results{max-height:300px;overflow:auto;margin:10px 0;border:1px solid var(--color-border);border-radius:8px}
#downloader-admin-entitlements .dl-admin-results label{display:flex;align-items:center;gap:9px;padding:8px 10px;border-bottom:1px solid var(--color-border);min-height:40px;overflow-wrap:anywhere}
#downloader-admin-entitlements .dl-admin-results p{padding:8px 10px}
#downloader-admin-entitlements .dl-admin-results label:last-child{border-bottom:0}
#downloader-admin-entitlements .dl-admin-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
#downloader-admin-entitlements :is(button,input,select):focus-visible{outline:3px solid var(--color-primary);outline-offset:2px}
`;
/** Draft is local only; a verified signed server receipt replaces saved state. */
export function mountEntitlementPicker(root,api){
  const doc=root.ownerDocument;
  const el=(tag,text='')=>Object.assign(doc.createElement(tag),{textContent:text});
  const button=(text)=>Object.assign(el('button',text),{type:'button'});
  const style=el('style',CSS);doc.head.append(style);
  const title=el('h2',t('downloader_bridge','Downloader access'));
  const intro=el('p',t('downloader_bridge','Choose people or groups who may download. An empty list grants no access.'));
  const status=el('p',t('downloader_bridge','Loading access settings…'));status.setAttribute('role','status');
  const chips={};
  const frames=Object.keys(KEYS).map(kind=>{
    const frame=el('fieldset');
    frame.append(el('legend',kind==='user'?t('downloader_bridge','Individual access'):t('downloader_bridge','Group access')));
    chips[kind]=el('div');chips[kind].className='dl-admin-chips';frame.append(chips[kind]);return frame;
  });
  const searchBox=el('div');searchBox.className='dl-admin-search';
  const type=el('select');type.setAttribute('aria-label',t('downloader_bridge','Directory type'));
  for(const [value,label] of [['user',t('downloader_bridge','People')],['group',t('downloader_bridge','Groups')]]){
    type.append(Object.assign(el('option',label),{value}));
  }
  const query=Object.assign(el('input'),{type:'search',maxLength:256,placeholder:t('downloader_bridge','Search directory')});
  query.setAttribute('aria-label',t('downloader_bridge','Search directory'));
  searchBox.append(type,query);
  const rows=el('div');rows.className='dl-admin-results';rows.setAttribute('aria-live','polite');
  const more=button(t('downloader_bridge','More results'));more.hidden=true;
  const actions=el('div');actions.className='dl-admin-actions';
  const save=button(t('downloader_bridge','Save access changes'));save.className='primary';
  const discard=button(t('downloader_bridge','Discard changes'));
  const reload=button(t('downloader_bridge','Retry loading'));reload.hidden=true;
  actions.append(save,discard,reload);
  root.replaceChildren(title,intro,status,...frames,searchBox,rows,more,actions);

  let saved=null,draft=null,busy=false,generation=0,timer,offset=0,results=[],hasMore=false;
  const kind=()=>type.value;
  function setStatus(text){status.textContent=text;}
  function controls(){
    const dirty=!!saved&&Object.keys(grantPatch(saved,draft)).length>0;
    save.disabled=busy||!dirty;discard.disabled=busy||!dirty;
    type.disabled=query.disabled=busy||!saved;
    more.disabled=busy||!saved;
    for(const control of root.querySelectorAll('.dl-admin-chips button,.dl-admin-results input'))control.disabled=busy||!saved;
  }
  function selected(){
    for(const k of Object.keys(KEYS)){
      chips[k].replaceChildren();
      if(!draft?.[k].size){chips[k].append(el('p',t('downloader_bridge','None selected')));continue;}
      for(const id of [...draft[k]].sort()){
        const remove=button(id+' ×');
        remove.setAttribute('aria-label',t('downloader_bridge','Remove {name}',{name:id}));
        remove.addEventListener('click',()=>{if(!busy){draft[k].delete(id);updated();renderRows();}});
        chips[k].append(remove);
      }
    }
    controls();
  }
  function updated(){selected();setStatus(Object.keys(grantPatch(saved,draft)).length?
    t('downloader_bridge','Unsaved access changes'):t('downloader_bridge','No unsaved changes'));}
  function renderRows(){
    rows.replaceChildren();
    if(!results.length)rows.append(el('p',t('downloader_bridge','No matching entries')));
    const k=kind();
    for(const id of results){
      const row=el('label'),check=Object.assign(el('input'),{type:'checkbox',checked:draft[k].has(id)});
      check.addEventListener('change',()=>{if(!busy){if(check.checked)draft[k].add(id);else draft[k].delete(id);updated();}});
      row.append(check,el('span',id));rows.append(row);
    }
    more.hidden=!hasMore;controls();
  }
  async function search(append=false){
    if(!saved||busy)return;
    const token=++generation,k=kind(),q=query.value,from=append?offset:0;
    more.hidden=true;
    if(!append){rows.replaceChildren(el('p',t('downloader_bridge','Searching directory…')));results=[];hasMore=false;offset=0;}
    try{
      const page=await api('/entitlement-directory?'+new URLSearchParams({kind:k,q,offset:String(from),limit:'30'}));
      if(token!==generation||!root.isConnected)return;
      if(!page||!Array.isArray(page.items)||page.items.length>30||!page.items.every(validId)||typeof page.has_more!=='boolean'||(page.has_more&&page.items.length===0))throw Error();
      results=[...new Set([...results,...page.items])];offset=from+page.items.length;hasMore=page.has_more;
      renderRows();
    }catch{
      if(token!==generation||!root.isConnected)return;
      if(!append)rows.replaceChildren();
      rows.append(el('p',t('downloader_bridge','Directory unavailable. Try searching again.')));
      more.hidden=!append;controls();
    }
  }
  function schedule(){
    ++generation;clearTimeout(timer);results=[];hasMore=false;offset=0;more.hidden=true;
    rows.replaceChildren(el('p',t('downloader_bridge','Searching directory…')));
    timer=setTimeout(()=>void search(),200);
  }
  query.addEventListener('input',schedule);type.addEventListener('change',schedule);
  more.addEventListener('click',()=>void search(true));
  discard.addEventListener('click',()=>{if(!saved||busy)return;draft=copy(saved);updated();renderRows();});
  save.addEventListener('click',async()=>{
    if(!saved||busy)return;
    const patch=grantPatch(saved,draft);if(!Object.keys(patch).length)return;
    busy=true;controls();setStatus(t('downloader_bridge','Saving access changes…'));
    try{
      const response=decodeGrants(await api('/entitlements','PUT',patch));
      for(const k of Object.keys(KEYS))if(KEYS[k] in patch&&!equal(response[k],draft[k]))throw Error();
      saved=response;draft=copy(saved);setStatus(t('downloader_bridge','Access changes saved'));
    }catch(error){setStatus(error?.unknownIdentity===true
      ?t('downloader_bridge','A selected person or group no longer exists. Remove it from your selection and try again. Your draft is kept.')
      :t('downloader_bridge','Could not save access changes. Your draft is kept.'));}
    finally{busy=false;selected();renderRows();}
  });
  async function load(){
    busy=true;reload.hidden=true;controls();setStatus(t('downloader_bridge','Loading access settings…'));
    try{saved=decodeGrants(await api('/entitlements'));draft=copy(saved);setStatus(t('downloader_bridge','No unsaved changes'));}
    catch{setStatus(t('downloader_bridge','Could not load access settings.'));reload.hidden=false;}
    finally{busy=false;selected();}
    if(saved)void search();
  }
  reload.addEventListener('click',()=>void load());controls();void load();
}
