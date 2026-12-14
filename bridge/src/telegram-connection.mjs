/** Native settings for the guarded Telegram connection.
 * The signed Core status is authoritative. Never replay a mutation on error.
 * Browser-only presentation: hidden -> known/unknown; one in-flight request.
 * Known views are disconnected, code, password, connected. Pending challenges
 * take precedence over a previously configured account. Only readback changes
 * the known view; confirmation is local and never changes server state.
 */
import {t} from './download-labels.mjs';

export function parseTelegramView(reply) {
  if (!reply || typeof reply.configured !== 'boolean'
      || ![null,'code_required','password_required'].includes(reply.pending))
    throw new Error('Invalid Telegram status');
  return {configured:reply.configured,pending:reply.pending};
}

export function telegramViewKind(view) {
  if (!view) return 'unknown';
  if (view.pending === 'code_required') return 'code';
  if (view.pending === 'password_required') return 'password';
  return view.configured ? 'connected' : 'disconnected';
}

export function telegramActionAllowed(view,action) {
  const kind=telegramViewKind(view);
  return (action==='start' && kind==='disconnected')
    || (action==='complete' && ['code','password'].includes(kind))
    || (action==='cancel' && ['code','password'].includes(kind))
    || (action==='disconnect' && kind==='connected');
}

function validReply(action,reply) {
  if (!reply || typeof reply !== 'object') return false;
  switch(action) {
    case 'start': return reply.phase==='code_required';
    case 'complete': return ['password_required','connected'].includes(reply.phase);
    case 'cancel': return reply.cancelled===true;
    case 'disconnect': return typeof reply.removed==='boolean'
      && (reply.removed ? typeof reply.remote_revoked==='boolean' : reply.remote_revoked===null);
    default:return false;
  }
}
function agreesWithReadback(action,reply,view) {
  if (!view || !validReply(action,reply)) return false;
  if (action==='start') return view.pending==='code_required';
  if (action==='complete') return reply.phase==='connected'
    ? view.configured && view.pending===null : view.pending===reply.phase;
  if (action==='cancel') return view.pending===null;
  return !view.configured && view.pending===null;
}

export function createTelegramConnectionPanel(doc,request,{admin=false,secure=true}={}) {
  const make=(tag,copy='')=>{const el=doc.createElement(tag);el.textContent=copy;return el;};
  const panel=make('section');panel.id=admin?'downloader-telegram-admin':'downloader-telegram-personal';
  panel.className='downloader-telegram-panel';panel.hidden=true;
  const title=make('h3',admin?t('downloader_bridge', 'Provide Telegram for all users'):t('downloader_bridge', 'Telegram connection'));
  const description=make('p',admin
    ?t('downloader_bridge', 'Cover public Telegram posts for other users. Optional.')
    :t('downloader_bridge', 'Download Telegram posts you have permission to access. Optional for other downloads.'));
  panel.append(title,description);
  if(admin)panel.append(make('p',t('downloader_bridge', 'Your account covers public posts for users without a connection. Private posts require their own account. Telegram may limit or suspend your account for its activity.')));
  const stateText=make('p');stateText.setAttribute('role','status');
  const feedback=make('p');feedback.setAttribute('role','status');
  const retry=make('button',t('downloader_bridge', 'Check Telegram connection'));retry.type='button';retry.hidden=true;
  panel.append(stateText,feedback,retry);
  const fields=[],buttons=[];
  function button(label,type='button',primary=false){
    const node=make('button',label);node.type=type;if(primary)node.className='primary';buttons.push(node);return node;
  }
  function field(form,name,label,type,pattern,maxLength){
    const input=make('input');input.id=panel.id+'-'+name;input.name=name;
    input.type=type;input.required=true;input.autocomplete='off';input.maxLength=maxLength;
    if(pattern)input.pattern=pattern;
    if(name==='api_id'||name==='code')input.inputMode='numeric';
    if(name==='phone')input.inputMode='tel';
    const holder=make('label',label);holder.htmlFor=input.id;holder.append(input);form.append(holder);fields.push(input);return input;
  }
  const credentials=make('form');credentials.autocomplete='off';credentials.hidden=true;
  const guide=make('p',t('downloader_bridge', 'Get your Telegram app credentials: '));
  const portal=make('a',t('downloader_bridge', 'Telegram API development tools'));
  portal.href='https://my.telegram.org/';portal.target='_blank';portal.rel='noopener noreferrer';
  guide.append(portal,doc.createTextNode(' '+t('downloader_bridge', 'Sign in, open API development tools, and copy the API ID and API hash.')));
  credentials.append(guide);
  const apiId=field(credentials,'api_id',t('downloader_bridge', 'API ID'),'text','[0-9]{1,10}',10);
  const apiHash=field(credentials,'api_hash',t('downloader_bridge', 'API hash'),'password','[a-fA-F0-9]{32}',32);
  const phone=field(credentials,'phone',t('downloader_bridge', 'Phone number'),'tel','[+][1-9][0-9]{6,14}',16);
  phone.placeholder='+';
  credentials.append(button(t('downloader_bridge', 'Request login code'),'submit',true));
  const codeForm=make('form');codeForm.autocomplete='off';codeForm.hidden=true;
  codeForm.append(make('p',t('downloader_bridge', 'Confirm your Telegram login.')));
  const code=field(codeForm,'code',t('downloader_bridge', 'Login code'),'password','[0-9]{4,10}',10);
  codeForm.append(button(t('downloader_bridge', 'Verify code'),'submit',true));
  const codeCancel=button(t('downloader_bridge', 'Cancel'));codeForm.append(codeCancel);
  const passwordForm=make('form');passwordForm.autocomplete='off';passwordForm.hidden=true;
  const password=field(passwordForm,'password',t('downloader_bridge', 'Telegram two-step verification password'),'password',null,256);
  passwordForm.append(button(t('downloader_bridge', 'Connect account'),'submit',true));
  const passwordCancel=button(t('downloader_bridge', 'Cancel'));passwordForm.append(passwordCancel);
  const connected=make('div');connected.hidden=true;
  const disconnect=button(t('downloader_bridge', 'Disconnect account'));
  connected.append(disconnect);
  const confirm=make('div');confirm.hidden=true;
  confirm.append(make('p',t('downloader_bridge', 'Stop new downloads using this account?')));
  const remove=button(t('downloader_bridge', 'Disconnect'),'button',true);
  const keep=button(t('downloader_bridge', 'Keep connection'));confirm.append(remove,keep);
  panel.append(credentials,codeForm,passwordForm,connected,confirm);
  let view=null, active=null, known=false, confirming=false;
  const denied=error=>[401,403,404].includes(error?.status);
  function clear(){for(const input of fields)input.value='';}
  function render(){
    const kind=telegramViewKind(view),busy=active!==null;
    panel.hidden=!known;
    stateText.textContent=busy?t('downloader_bridge', 'Checking Telegram connection…')
      :kind==='unknown'?t('downloader_bridge', 'Telegram connection status unavailable.')
      :kind==='code'?t('downloader_bridge', 'Login code requested')
      :kind==='password'?t('downloader_bridge', 'Second step required')
      :kind==='connected'?t('downloader_bridge', 'Connection saved'):t('downloader_bridge', 'Not connected');
    credentials.hidden=!secure||kind!=='disconnected';
    codeForm.hidden=!secure||kind!=='code';
    passwordForm.hidden=!secure||kind!=='password';
    connected.hidden=kind!=='connected'||confirming||!secure;
    confirm.hidden=kind!=='connected'||!confirming||!secure;
    retry.hidden=kind!=='unknown'||!known;
    retry.disabled=busy;
    for(const node of [...fields,...buttons])node.disabled=busy||!secure;
  }
  async function read(){
    try{
      view=parseTelegramView(await request('status',{}));known=true;
    }catch(error){
      view=null;if(denied(error))known=false;
      return false;
    }
    return true;
  }
  function run(work,focus=false){
    if(active)return active;
    // Defer work until the single-flight lock is established.
    active=Promise.resolve().then(work).finally(()=>{
      active=null;render();
      if(focus&&known&&secure){
        const target=({disconnected:apiId,code,password,connected:disconnect})[telegramViewKind(view)];
        if(target&&!target.disabled)target.focus();
      }
    });
    render();return active;
  }
  function refresh(){
    return run(async()=>{
      confirming=false;clear();
      const ok=await read();
      feedback.textContent=!ok&&known
        ?t('downloader_bridge', 'Could not verify the connection. Check again before retrying.')
        :!secure&&ok?t('downloader_bridge', 'Use a secure browser connection to connect Telegram.'): '';
    });
  }
  function perform(action,payload={}){
    if(active||!known||!secure||!telegramActionAllowed(view,action)
        ||(action==='disconnect'&&!confirming))return;
    if(action==='complete'&&((view.pending==='code_required')!==Object.hasOwn(payload,'code')))return;
    confirming=false;clear();
    return run(async()=>{
      feedback.textContent='';
      let reply=null;
      try{reply=await request(action,payload);}catch{/* Never render provider details. */}
      // Scrub the local request object once the request completes.
      for(const key of Object.keys(payload))delete payload[key];
      const verified=await read();
      if(!verified){
        feedback.textContent=t('downloader_bridge', 'Could not verify the connection. Check again before retrying.');
      }else if(!agreesWithReadback(action,reply,view)){
        feedback.textContent=t('downloader_bridge', 'Telegram could not confirm the action. Check the current step and try again.');
      }else if(action==='disconnect'&&reply.removed&&!reply.remote_revoked){
        feedback.textContent=t('downloader_bridge', 'Connection removed here. Revoke the session in Telegram Settings → Devices.');
      }else if(action==='disconnect'){
        feedback.textContent=t('downloader_bridge', 'Telegram connection removed.');
      }else if(action==='complete'&&view.configured&&view.pending===null){
        feedback.textContent=t('downloader_bridge', 'Telegram connection saved.');
      }
    },true);
  }
  credentials.addEventListener('submit',event=>{
    event.preventDefault();
    const id=Number(apiId.value);
    if(!/^[0-9]{1,10}$/.test(apiId.value)||!Number.isInteger(id)||id<1||id>2147483647
        ||!/^[a-fA-F0-9]{32}$/.test(apiHash.value)||!/^\+[1-9][0-9]{6,14}$/.test(phone.value)){
      feedback.textContent=t('downloader_bridge', 'Check the API ID, API hash and international phone number.');return;
    }
    void perform('start',{api_id:id,api_hash:apiHash.value,phone:phone.value});
  });
  codeForm.addEventListener('submit',event=>{
    event.preventDefault();if(/^[0-9]{4,10}$/.test(code.value))void perform('complete',{code:code.value});
  });
  passwordForm.addEventListener('submit',event=>{
    event.preventDefault();if(password.value.length>0&&password.value.length<=256)void perform('complete',{password:password.value});
  });
  for(const control of [codeCancel,passwordCancel])control.addEventListener('click',()=>{void perform('cancel');});
  disconnect.addEventListener('click',()=>{if(!active&&telegramViewKind(view)==='connected'){confirming=true;render();remove.focus();}});
  keep.addEventListener('click',()=>{confirming=false;render();disconnect.focus();});
  remove.addEventListener('click',()=>{void perform('disconnect');});
  retry.addEventListener('click',()=>{void refresh();});
  render();return {element:panel,refresh};
}
