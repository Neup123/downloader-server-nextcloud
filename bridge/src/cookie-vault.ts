import {t} from './download-labels.mjs';
/** Shared personal and administrator cookie-vault controls. Never rehydrate or log cookie values. */
type Api = <T>(path:string,method?:string,payload?:unknown)=>Promise<T>;
type CookieRecord={filename:string;size_bytes?:number;authentication_status?:'expired_or_invalid'|'valid'};
const EXTENSION='https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc';
function node<K extends keyof HTMLElementTagNameMap>(tag:K,copy=''):HTMLElementTagNameMap[K]{
  const el=document.createElement(tag);el.textContent=copy;return el;
}
function iconButton(name:string,label:string):HTMLButtonElement{
  const el=node('button',label);el.type='button';el.title=name;el.setAttribute('aria-label',name);
  el.className='downloader-vault-action';return el;
}
function utf8Base64(content:Uint8Array):string{
  let binary='';
  for(let offset=0;offset<content.length;offset+=8192){
    binary+=String.fromCharCode(...content.subarray(offset,offset+8192));
  }
  return btoa(binary);
}
function safeSite(value:string):string|null{
  try{
    const input=value.trim().replace(/^https?:\/\//i,'').split('/')[0].toLowerCase();
    if(!/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(input))return null;
    return input;
  }catch{return null;}
}
export function renderCookieVault(host:HTMLElement,api:Api,targetSite:string|null=null,provided=false):void{
  const area=node('section');area.className='downloader-vault';
  area.id=provided?'downloader-provided-cookies':'downloader-site-cookies';
  area.hidden=provided;
  area.append(node('h3',provided?t('downloader_bridge', 'Provide for all users'):t('downloader_bridge', 'Site cookies')));
  if(provided)area.append(node('p',t('downloader_bridge', 'If an entitled user has no personal cookies for a matching site, downloads use your account. Rate limits and account suspension risk are yours. Cookies are encrypted; revoke access for future downloads by removing the site. Already-running downloads may retain their session.')));
  const help=node('p',t('downloader_bridge', 'To connect a website: log in to that website in your browser, install '));
  const ext=node('a','Get cookies.txt LOCALLY');ext.href=EXTENSION;ext.target='_blank';
  ext.rel='noopener noreferrer';
  help.append(ext,document.createTextNode(t('downloader_bridge', ', click the extension while on the website, export cookies.txt, then paste or upload it here.')));
  const warning=node('p',t('downloader_bridge', 'Keep cookies private: they are effectively a password. Anyone holding them can use your logged-in session. Do not use the older “Get cookies.txt” extension (without “LOCALLY”); it was removed for sending users’ data to a remote server.'));
  warning.className='downloader-vault-warning';
  const feedback=node('p');feedback.setAttribute('role','status');feedback.setAttribute('aria-live','polite');
  const rows=node('div');rows.className='downloader-vault-sites';
  rows.setAttribute('role','listbox');rows.setAttribute('aria-label',t('downloader_bridge', 'Saved site cookies'));
  const add=iconButton(t('downloader_bridge', 'Add site cookies'),'+');
  const remove=iconButton(t('downloader_bridge', 'Remove selected site cookies'),'−');
  const up=iconButton(t('downloader_bridge', 'Move selected site cookies up'),'▲');
  const down=iconButton(t('downloader_bridge', 'Move selected site cookies down'),'▼');
  const toolbar=node('div');toolbar.className='downloader-vault-toolbar';
  const left=node('div');left.className='downloader-vault-toolbar-group';left.append(add,remove);
  const right=node('div');right.className='downloader-vault-toolbar-group';right.append(up,down);
  toolbar.append(left);if(!provided)toolbar.append(right);
  const reset=node('button',t('downloader_bridge', 'Reset cookies to default'));reset.type='button';reset.className='downloader-vault-reset';
  const site=node('input');site.type='text';site.placeholder='example.com';site.autocomplete='off';
  const paste=node('textarea');paste.rows=4;paste.placeholder='# Netscape HTTP Cookie File';paste.autocomplete='off';
  const upload=node('input');upload.type='file';upload.accept='.txt,.cookies,text/plain';
  const submit=iconButton(t('downloader_bridge', 'Save site cookies'),t('downloader_bridge', 'Save cookies'));submit.type='submit';submit.classList.add('primary');
  const form=node('form');form.append(wrap(t('downloader_bridge', 'Website'),site),wrap(t('downloader_bridge', 'Paste cookies.txt'),paste),wrap(t('downloader_bridge', 'Or upload cookies.txt'),upload),submit);
  const testLink=node('input');testLink.type='url';testLink.autocomplete='off';testLink.required=true;
  const testButton=iconButton(t('downloader_bridge', 'Test selected site cookies'),t('downloader_bridge', 'Test cookies'));testButton.type='submit';
  const testForm=node('form');testForm.className='downloader-vault-test';testForm.hidden=true;
  testForm.append(wrap(t('downloader_bridge', 'Protected media link (HTTPS)'),testLink),testButton);
  area.append(help,warning,rows,toolbar);if(!provided)area.append(testForm,reset);area.append(form,feedback);host.append(area);
  function wrap(text:string,input:HTMLElement){const el=node('label',text);el.append(input);return el;}
  let records:CookieRecord[]=[];
  let selected:string|null=null;
  let pendingSite=targetSite ? safeSite(targetSite) : null;
  if(pendingSite)site.value=pendingSite;
  let working=false;
  const rowButtons=new Map<string,HTMLButtonElement>();
  function syncSelection(){
    const index=records.findIndex(entry=>entry.filename===selected);
    for(const [filename,button] of rowButtons){
      const active=filename===selected;
      button.classList.toggle('is-selected',active);
      button.setAttribute('aria-selected',String(active));button.disabled=working;
    }
    add.disabled=working;remove.disabled=working||index<0;
    up.disabled=working||index<=0;down.disabled=working||index<0||index===records.length-1;
    reset.disabled=working||records.length===0;
    testForm.hidden=index<0;testLink.disabled=working;testButton.disabled=working||index<0;
  }
  function setWorking(value:boolean){
    working=value;site.disabled=value;paste.disabled=value;upload.disabled=value;submit.disabled=value;
    syncSelection();
  }
  function draw(){
    rows.replaceChildren();rowButtons.clear();
    if(!records.length)rows.append(node('p',t('downloader_bridge', 'Not set — no site cookies saved.')));
    for(const entry of records){
      const name=entry.filename.slice(0,-4);
      const row=iconButton(t('downloader_bridge', 'Select site cookies for {site}', {site:name}),'');row.className='downloader-vault-site';
      row.setAttribute('role','option');
      const title=node('span',name);title.className='downloader-vault-site-name';
      const status=node('span',provided?t('downloader_bridge', 'Provided · validity not tested'):entry.authentication_status==='expired_or_invalid'
        ? t('downloader_bridge', 'Expired or invalid · replace cookies')
        : entry.authentication_status==='valid'
          ? t('downloader_bridge', 'Valid · tested link only')
          : t('downloader_bridge', 'Saved · validity not tested'));status.className='downloader-vault-site-status';
      row.append(title,status);
      row.addEventListener('click',()=>selectEntry(entry.filename));
      rowButtons.set(entry.filename,row);rows.append(row);
    }
    syncSelection();
  }
  function selectEntry(filename:string|null){
    pendingSite=null;
    selected=filename;
    site.value=filename?filename.slice(0,-4):'';
    paste.value='';upload.value='';testLink.value='';syncSelection();
  }
  // A slow listing must not overwrite anything the user has already typed.
  site.addEventListener('input',()=>{pendingSite=null;});
  paste.addEventListener('input',()=>{pendingSite=null;});
  upload.addEventListener('change',()=>{pendingSite=null;});
  async function refresh():Promise<boolean>{
    try{
      const incoming=(await api<CookieRecord[]>('/cookies'))
        .filter(entry=>typeof entry.filename==='string'&&entry.filename.endsWith('.txt'));
      const known=new Set(records.map(entry=>entry.filename));
      records=[...records.flatMap(old=>incoming.filter(entry=>entry.filename===old.filename)),
        ...incoming.filter(entry=>!known.has(entry.filename))];
      if(selected&&!records.some(entry=>entry.filename===selected)){
        selected=null;site.value='';paste.value='';upload.value='';
      }
      if(pendingSite){
        const matches=records.filter(entry=>{
          const domain=safeSite(entry.filename.slice(0,-4));
          return domain!==null && (pendingSite===domain || pendingSite!.endsWith('.'+domain));
        }).sort((a,b)=>b.filename.length-a.filename.length);
        if(matches.length)selectEntry(matches[0].filename);
        else site.value=pendingSite;
        pendingSite=null;
      }
      draw();area.hidden=false;return true;
    }catch{if(provided){area.hidden=true;records=[];selectEntry(null);draw();}feedback.textContent=t('downloader_bridge', 'Could not load saved site cookie status.');return false;}
  }
  function move(offset:number){
    const index=records.findIndex(entry=>entry.filename===selected);
    const target=index+offset;
    if(working||index<0||target<0||target>=records.length)return;
    [records[index],records[target]]=[records[target],records[index]];
    draw();if(selected)rowButtons.get(selected)?.focus();
  }
  add.addEventListener('click',()=>{selectEntry(null);site.focus();});
  up.addEventListener('click',()=>move(-1));down.addEventListener('click',()=>move(1));
  remove.addEventListener('click',()=>{
    const index=records.findIndex(entry=>entry.filename===selected);
    if(working||index<0)return;
    const entry=records[index];
    const next=records[index+1]?.filename??records[index-1]?.filename??null;
    setWorking(true);
    void (async()=>{
      try{
        await api('/cookies/'+encodeURIComponent(entry.filename),'DELETE');
        selected=next;
        if(await refresh()){
          selectEntry(selected);feedback.textContent=t('downloader_bridge', 'Cookies removed for {site}', {site:entry.filename.slice(0,-4)});
        }
      }catch{feedback.textContent=t('downloader_bridge', 'Could not remove those cookies.');if(provided)await refresh();}
      finally{setWorking(false);}
    })();
  });
  reset.addEventListener('click',()=>{
    if(provided||working||!records.length)return;
    setWorking(true);
    void (async()=>{
      try{
        for(const entry of records)await api('/cookies/'+encodeURIComponent(entry.filename),'DELETE');
        selected=null;
        if(await refresh()){
          selectEntry(null);feedback.textContent=t('downloader_bridge', 'Site cookies reset to default.');
        }
      }catch{
        feedback.textContent=t('downloader_bridge', 'Could not reset site cookies.');await refresh();
      }finally{setWorking(false);}
    })();
  });
  testForm.addEventListener('submit',event=>{
    event.preventDefault();
    if(provided||working||!selected)return;
    const filename=selected;
    const url=testLink.value.trim();
    try{
      const parsed=new URL(url);
      const domain=filename.slice(0,-4).toLowerCase();
      if(parsed.protocol!=='https:'||parsed.username||parsed.password||
          !(parsed.hostname===domain||parsed.hostname.endsWith('.'+domain)))throw Error();
    }catch{feedback.textContent=t('downloader_bridge', 'Enter a protected HTTPS media link from the selected site.');return;}
    setWorking(true);feedback.textContent=t('downloader_bridge', 'Testing saved cookies…');
    void (async()=>{
      try{
        const result=await api<{result:string}>('/cookies/'+encodeURIComponent(filename)+'/test','POST',{url});
        await refresh();
        feedback.textContent=result.result==='valid'
          ? t('downloader_bridge', 'Cookies worked for this link.')
          : result.result==='expired_or_invalid'
            ? t('downloader_bridge', 'Cookies were rejected. Replace them and try again.')
            : t('downloader_bridge', 'Could not verify cookies. Try a link that requires sign-in.');
      }catch{feedback.textContent=t('downloader_bridge', 'Could not test cookies. Check the link and try again.');}
      finally{testLink.value='';setWorking(false);}
    })();
  });
  form.addEventListener('submit',event=>{
    event.preventDefault();
    if(working)return;
    const domain=safeSite(site.value);
    if(!domain||(provided&&site.value.trim().toLowerCase()!==domain)){feedback.textContent=t('downloader_bridge', 'Enter a valid site domain (for example example.com).');return;}
    setWorking(true);
    void (async()=>{
      try{
        const bytes=upload.files?.length?new Uint8Array(await upload.files[0].arrayBuffer()):
          new TextEncoder().encode(paste.value);
        if(!bytes.length||bytes.length>1_000_000)throw Error(t('downloader_bridge', 'Choose a cookies.txt file of up to 1 MB.'));
        const first=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
        if(!first.includes('# Netscape HTTP Cookie File')&&!first.includes('\t'))
          throw Error(t('downloader_bridge', 'Provide cookies.txt in Netscape format.'));
        await api('/cookies/'+encodeURIComponent(domain+'.txt'),'PUT',{content_base64:utf8Base64(bytes)});
        paste.value='';upload.value='';feedback.textContent=t('downloader_bridge', 'Cookies stored for {site}.', {site:domain});
        selected=domain+'.txt';await refresh();
      }catch(error){feedback.textContent=error instanceof Error?error.message:t('downloader_bridge', 'Could not save cookies.');if(provided)await refresh();}
      finally{setWorking(false);}
    })();
  });
  draw();void refresh();
}
