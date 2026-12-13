/** Native settings panel: global service modes are never per-user options. */
import {t} from './download-labels.mjs';

export const SERVICE_MODES = Object.freeze(['off', 'always', 'on-demand']);
const STATES = ['stopped', 'starting', 'running', 'stopping'];
export function parseServiceSettings(reply, engine) {
  if (!reply || reply.engine !== engine || !reply.settings
    || !SERVICE_MODES.includes(reply.settings.mode) || !STATES.includes(reply.state)
    || !(reply.service_error === null || typeof reply.service_error === 'string')
    || (reply.activation_available !== undefined && typeof reply.activation_available !== 'boolean')) {
    throw new Error('Invalid service settings response');
  }
  return {mode: reply.settings.mode, state: reply.state, failed: Boolean(reply.service_error), available: reply.activation_available === true};
}

export function createBackgroundServicePanel(doc, request) {
  const make = (tag, value='') => {
    const node=doc.createElement(tag);node.textContent=value;return node;
  };
  const services = [
    {id:'pyload', name:'pyLoad', help:t('downloader_bridge', 'Downloads from file hosting sites. Estimated idle memory: 50–150 MB.')},
    {id:'cobalt', name:'cobalt', help:t('downloader_bridge', 'Fallback for supported social media downloads. Estimated idle memory: 100–150 MB.')},
  ];
  const labels = {
    off:t('downloader_bridge', 'Off'),
    always:t('downloader_bridge', 'Always on'),
    'on-demand':t('downloader_bridge', 'On-demand'),
  };
  const states = {
    stopped:t('downloader_bridge', 'Stopped'),
    starting:t('downloader_bridge', 'Starting'),
    running:t('downloader_bridge', 'Running'),
    stopping:t('downloader_bridge', 'Stopping'),
  };
  const panel=make('section');panel.className='downloader-service-panel';panel.hidden=true;
  const notice=make('p');notice.setAttribute('role','status');
  const retry=make('button',t('downloader_bridge', 'Refresh service settings'));retry.type='button';retry.hidden=true;
  panel.append(make('h3',t('downloader_bridge', 'Enable with caution')),
    make('p',t('downloader_bridge', 'These administrator settings apply to everyone. Off prevents use. On-demand starts only when needed; Always on keeps the service running.')),notice,retry);
  const rows=new Map();
  let active=null, authorized=false, denied=false;
  for(const service of services){
    const box=make('fieldset');box.className='downloader-service-group';
    const choices=make('div');choices.className='downloader-service-modes';
    choices.setAttribute('role','group');choices.setAttribute('aria-label',
      t('downloader_bridge', '{service} service mode',{service:service.name}));
    const buttons=new Map();
    for(const mode of SERVICE_MODES){
      const button=make('button',labels[mode]);button.type='button';button.disabled=true;
      button.setAttribute('aria-pressed','false');
      button.addEventListener('click',()=>{void save(service.id,mode);});
      buttons.set(mode,button);choices.append(button);
    }
    const status=make('p');status.setAttribute('role','status');
    box.append(make('legend',service.name),make('p',service.help),choices,status);
    rows.set(service.id,{buttons,status,data:null});panel.append(box);
  }
  const lock=()=>{for(const row of rows.values())for(const b of row.buttons.values())b.disabled=true;};
  function show(){
    for(const row of rows.values()){
      for(const [mode,b] of row.buttons){
        b.setAttribute('aria-pressed',String(row.data?.mode===mode));
        b.disabled=!authorized||!row.data||(mode!=='off'&&!row.data.available);
      }
      row.status.textContent=row.data
        ? t('downloader_bridge', 'Service status: {state}',{state:states[row.data.state]})
          +(row.data.failed?' · '+t('downloader_bridge', 'Service requires administrator attention.'):'')
          +(!row.data.available?' · '+t('downloader_bridge', 'This service cannot be enabled in the current installation.'):'')
        : t('downloader_bridge', 'Service status unavailable');
    }
  }
  function authError(error){return error?.status===401||error?.status===403;}
  function hide(){
    denied=true;authorized=false;panel.hidden=true;
    for(const row of rows.values())row.data=null;
    lock();show();
  }
  async function refresh(){
    if(active)return active;
    if(denied)return;
    lock();
    active=(async()=>{
      const results=await Promise.all(services.map(async ({id})=>{
        try{return {id,data:parseServiceSettings(await request(id,'GET'),id)};}
        catch(error){return {id,error};}
      }));
      if(results.some(result=>authError(result.error))){hide();return;}
      if(!authorized&&!results.every(result=>result.data)){return;}
      authorized=true;panel.hidden=false;
      for(const result of results)rows.get(result.id).data=result.data??null;
      const failed=results.some(result=>result.error);
      notice.textContent=failed?t('downloader_bridge', 'Could not load background services.'): '';
      retry.hidden=!failed;
      show();
    })().finally(()=>{active=null;});
    return active;
  }
  async function save(engine,mode){
    const row=rows.get(engine);
    if(active||!authorized||!row?.data||!SERVICE_MODES.includes(mode)||(mode!=='off'&&!row.data.available))return;
    lock();
    notice.textContent=t('downloader_bridge', 'Saving changes…');
    active=(async()=>{
      try{
        const data=parseServiceSettings(await request(engine,'PUT',{settings:{mode}}),engine);
        if(data.mode!==mode)throw new Error('Service mode not confirmed');
        row.data=data;
        notice.textContent=t('downloader_bridge', 'Service mode saved.');
        retry.hidden=true;
      }catch(error){
        if(authError(error)){hide();return;}
        row.data=null;
        notice.textContent=t('downloader_bridge', 'Could not verify service mode. Refresh before trying again.');
        retry.hidden=false;
      }
      show();
    })().finally(()=>{active=null;});
    return active;
  }
  retry.addEventListener('click',()=>{void refresh();});
  return {element:panel,refresh};
}
