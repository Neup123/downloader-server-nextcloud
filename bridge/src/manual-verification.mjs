/** Native human-only verification. The signed gateway owns authorization,
 * task validation and single-use answer submission. No provider traffic. */
import {downloadTitle,verificationTimeLabel,t} from './download-labels.mjs';

export function parseManualTask(data) {
  if(!data || typeof data.verification_id!=='string' || !/^[0-9a-f]{32}$/.test(data.verification_id)
    || !Number.isInteger(data.seconds_remaining) || data.seconds_remaining<1 || data.seconds_remaining>3600)
    return null;
  const task={id:data.verification_id,seconds:data.seconds_remaining};
  if(data.kind==='interactive'){
    const text=(value,limit)=>typeof value==='string' && value.trim() && Array.from(value).length<=limit
      && !/[\p{C}\p{Zl}\p{Zp}]/u.test(value);
    if(Object.keys(data).length!==5 || !text(data.prompt,240)
      || !Array.isArray(data.choices) || data.choices.length<2 || data.choices.length>6
      || !data.choices.every(choice=>text(choice,80)) || new Set(data.choices).size!==data.choices.length)
      return null;
    return {...task,prompt:data.prompt,choices:data.choices};
  }
  if(data.kind!==undefined || !['image/png','image/jpeg'].includes(data.image_mime)
    || typeof data.image_base64!=='string' || !data.image_base64.length || data.image_base64.length>131072
    || !/^[A-Za-z0-9+/]+={0,2}$/.test(data.image_base64) || data.image_base64.length%4!==0)
    return null;
  return {...task,src:'data:'+data.image_mime+';base64,'+data.image_base64};
}

export function showVerificationDialog(job,api,onAccepted) {
  if(document.querySelector('dialog.downloader-verification-dialog[open]'))return;
  const make=(tag,text='')=>{const el=document.createElement(tag);el.textContent=text;return el;};
  const dlg=make('dialog');dlg.className='downloader-library-modal downloader-verification-dialog';
  const heading=make('h2',t('downloader_bridge', 'Verify download'));heading.id='downloader-verification-heading';
  dlg.setAttribute('aria-labelledby',heading.id);
  const title=make('p',downloadTitle(job));title.dir='auto';
  const status=make('p');status.setAttribute('role','status');
  const remaining=make('p');remaining.hidden=true;
  const form=make('form');form.hidden=true;form.autocomplete='off';
  const img=make('img');img.alt=t('downloader_bridge', 'Verification image');
  const label=make('label',t('downloader_bridge', 'Enter the text shown'));
  const answer=make('input');answer.type='text';answer.required=true;answer.maxLength=128;
  answer.autocomplete='off';answer.spellcheck=false;label.append(answer);
  const choiceLabel=make('label');
  const prompt=make('span');prompt.dir='auto';
  const select=make('select');select.required=true;
  choiceLabel.append(prompt,select);
  const submit=make('button',t('downloader_bridge', 'Submit verification'));submit.type='submit';submit.className='library-primary';
  form.append(img,label,choiceLabel,submit);
  const refresh=make('button',t('downloader_bridge', 'Check current verification'));refresh.type='button';refresh.hidden=true;
  const close=make('button',t('downloader_bridge', 'Close'));close.type='button';
  const actions=make('div');actions.className='modal-actions';actions.append(refresh,close);
  dlg.append(heading,title,status,remaining,form,actions);document.body.append(dlg);
  // One writer for dialog-only state: loading -> ready/unavailable; ready ->
  // submitting/expired; submitting -> accepted/unavailable; unavailable or
  // expired -> loading by deliberate refresh; close from any state. No job write.
  let phase='loading',task=null,deadline=0,closed=false;
  function clearTask(){
    task=null;answer.value='';img.removeAttribute('src');prompt.textContent='';select.replaceChildren();
  }
  function setPhase(next,message){
    phase=next;status.textContent=message;
    form.hidden=next!=='ready';remaining.hidden=next!=='ready';
    const ready=next==='ready',interactive=Boolean(task?.choices);
    img.hidden=label.hidden=interactive;
    choiceLabel.hidden=!interactive;
    answer.disabled=!ready||interactive;select.disabled=!ready||!interactive;
    submit.disabled=!ready;
    refresh.hidden=!['unavailable','expired'].includes(next);
    if(next!=='ready')clearTask();
  }
  function tick(){
    if(phase!=='ready')return;
    const seconds=Math.max(0,Math.ceil((deadline-performance.now())/1000));
    remaining.textContent=verificationTimeLabel(seconds);
    if(seconds===0)setPhase('expired',t('downloader_bridge', 'Verification time expired. Check for a new challenge.'));
  }
  async function load(){
    if(closed)return;
    setPhase('loading',t('downloader_bridge', 'Loading verification…'));
    try{
      const data=parseManualTask(await api('/pyload/manual/task','POST',{job_id:job.id}));
      if(closed)return;
      if(!data)throw Error();
      task=data;deadline=performance.now()+data.seconds*1000;
      if(data.choices){
        prompt.textContent=data.prompt;
        const placeholder=make('option',t('downloader_bridge', 'Choose an answer'));
        placeholder.value='';placeholder.disabled=true;placeholder.selected=true;select.append(placeholder);
        data.choices.forEach((text,index)=>{
          const option=make('option',text);option.value=String(index+1);select.append(option);
        });
      }else img.src=data.src;
      setPhase('ready',t('downloader_bridge', 'Complete verification to continue your download.'));
      tick();if(phase==='ready')(data.choices?select:answer).focus();
    }catch{
      if(!closed)setPhase('unavailable',t('downloader_bridge', 'No supported verification is available. The check may have expired or require another method.'));
    }
  }
  img.addEventListener('error',()=>{
    if(phase==='ready')setPhase('unavailable',t('downloader_bridge', 'Could not display the verification image. Check for the current challenge.'));
  });
  form.addEventListener('submit',async event=>{
    event.preventDefault();tick();
    if(phase!=='ready'||!task)return;
    const value=task.choices?select.value:answer.value;
    if(!value.trim()||value.length>128||/[\x00-\x1f\x7f]/.test(value))return;
    const payload={job_id:job.id,verification_id:task.id,answer:value};
    setPhase('submitting',t('downloader_bridge', 'Submitting verification…'));
    try{
      const reply=await api('/pyload/manual/answer','POST',payload);
      if(closed)return;
      if(reply?.accepted!==true)throw Error();
      // Acknowledgement is not proof of correct answer or resumed transfer.
      setPhase('accepted',t('downloader_bridge', 'Verification answer received. Check download progress for the result.'));
      onAccepted();close.focus();
    }catch{
      if(!closed)setPhase('unavailable',t('downloader_bridge', 'Could not confirm the answer. Check the current challenge before trying again.'));
    }finally{payload.answer='';}
  });
  refresh.addEventListener('click',()=>{if(['unavailable','expired'].includes(phase))void load();});
  close.addEventListener('click',()=>dlg.close());
  dlg.addEventListener('click',event=>{
    if(event.target!==dlg)return;
    const rect=dlg.getBoundingClientRect();
    if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)dlg.close();
  });
  dlg.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&dlg.open){event.preventDefault();event.stopPropagation();dlg.close();}
  });
  const timer=window.setInterval(tick,250);
  dlg.addEventListener('close',()=>{closed=true;clearTask();window.clearInterval(timer);dlg.remove();},{once:true});
  dlg.showModal();void load();
}
