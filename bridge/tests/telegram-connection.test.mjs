import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import {createTelegramConnectionPanel,parseTelegramView,telegramViewKind,telegramActionAllowed} from '../src/telegram-connection.mjs';

class Element {
  constructor(tagName){this.tagName=tagName;this.children=[];this.attrs={};this.events={};this.textContent='';this.hidden=false;this.disabled=false;this.value='';}
  append(...nodes){this.children.push(...nodes);}
  setAttribute(name,value){this.attrs[name]=value;}
  addEventListener(name,fn){this.events[name]=fn;}
  click(){if(!this.disabled)this.events.click?.();}
  submit(){this.events.submit?.({preventDefault(){}});}
  focus(){this.focused=true;}
}
const doc={createElement:tag=>new Element(tag),createTextNode:text=>Object.assign(new Element('#text'),{textContent:text})};
const all=node=>[node,...node.children.flatMap(all)];
const find=(panel,predicate)=>{const node=all(panel.element).find(predicate);assert.ok(node);return node;};
const input=(panel,name)=>find(panel,node=>node.name===name);
const button=(panel,label)=>find(panel,node=>node.tagName==='button'&&node.textContent===label);
const forms=panel=>all(panel.element).filter(node=>node.tagName==='form');
const text=panel=>all(panel.element).map(node=>node.textContent).join(' ');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const failure=status=>Object.assign(new Error('PRIVATE_FIXTURE_DETAIL'),{status});
const view=(configured=false,pending=null)=>({configured,pending});
function credentials(panel){
  input(panel,'api_id').value='123';
  input(panel,'api_hash').value='0'.repeat(32);
  input(panel,'phone').value='+10000000000';
}
function fixture(){
  let current=view();const calls=[];
  return {calls,request:async(action,body)=>{
    calls.push({action,body:{...body}});
    if(action==='status')return {...current};
    if(action==='start'){current=view(false,'code_required');return {phase:'code_required'};}
    if(action==='complete'&&body.code){current=view(false,'password_required');return {phase:'password_required'};}
    if(action==='complete'&&body.password){current=view(true);return {phase:'connected'};}
    if(action==='cancel'){current=view(current.configured);return {cancelled:true};}
    if(action==='disconnect'){current=view();return {removed:true,remote_revoked:false};}
    throw Error('unexpected action');
  }};
}

test('canonical view and operation guards fail closed on malformed replies',()=>{
  for(const bad of [null,{},view('false'),view(false,'unknown'),{configured:true}])assert.throws(()=>parseTelegramView(bad));
  const cases=[[null,'unknown',[]],[view(),'disconnected',['start']],[view(true),'connected',['disconnect']],
    [view(false,'code_required'),'code',['complete','cancel']],[view(true,'password_required'),'password',['complete','cancel']]];
  for(const [state,kind,allowed] of cases){
    assert.equal(telegramViewKind(state),kind);
    for(const action of ['start','complete','cancel','disconnect','status'])assert.equal(telegramActionAllowed(state,action),allowed.includes(action));
  }
});

test('native flow reads status, clears fields, resumes challenges, verifies writes and disconnects',async()=>{
  const mock=fixture();
  const panel=createTelegramConnectionPanel(doc,mock.request);
  assert.equal(panel.element.hidden,true);
  await panel.refresh();
  assert.equal(panel.element.hidden,false);
  assert.equal(forms(panel)[0].hidden,false);
  assert.equal(find(panel,node=>node.tagName==='a').href,'https://my.telegram.org/');
  credentials(panel);forms(panel)[0].submit();forms(panel)[0].submit();await tick();
  assert.deepEqual(mock.calls.map(x=>x.action),['status','start','status']);
  assert.deepEqual(mock.calls[1].body,{api_id:123,api_hash:'0'.repeat(32),phone:'+10000000000'});
  assert.equal(input(panel,'api_hash').value,'');
  assert.equal(forms(panel)[1].hidden,false);
  const resumed=createTelegramConnectionPanel(doc,mock.request);
  await resumed.refresh();assert.equal(forms(resumed)[1].hidden,false);
  input(resumed,'code').value='00000';forms(resumed)[1].submit();await tick();
  assert.equal(input(resumed,'code').value,'');
  assert.equal(forms(resumed)[2].hidden,false);
  input(resumed,'password').value='fixture-only';forms(resumed)[2].submit();await tick();
  assert.equal(input(resumed,'password').value,'');
  assert.match(text(resumed),/Telegram connection saved/);
  button(resumed,'Disconnect account').click();
  button(resumed,'Keep connection').click();
  assert.equal(mock.calls.filter(c=>c.action==='disconnect').length,0);
  button(resumed,'Disconnect account').click();button(resumed,'Disconnect').click();await tick();
  assert.equal(forms(resumed)[0].hidden,false);
  assert.match(text(resumed),/Revoke the session in Telegram Settings/);
  assert.deepEqual(mock.calls.slice(-2).map(x=>x.action),['disconnect','status']);
});

test('administrator view is isolated and permission denial hides all controls',async()=>{
  const personal=fixture(),admin=fixture();
  const p=createTelegramConnectionPanel(doc,personal.request);
  const a=createTelegramConnectionPanel(doc,admin.request,{admin:true});
  await Promise.all([p.refresh(),a.refresh()]);
  assert.notEqual(p.element.id,a.element.id);
  assert.ok(!text(p).includes('suspend your account'));
  assert.ok(text(a).includes('suspend your account'));
  credentials(a);forms(a)[0].submit();await tick();
  assert.deepEqual(personal.calls.map(c=>c.action),['status']);
  assert.equal(forms(p)[0].hidden,false);
  const denied=createTelegramConnectionPanel(doc,async()=>{throw failure(403);},{admin:true});
  await denied.refresh();assert.equal(denied.element.hidden,true);
  const disabled=createTelegramConnectionPanel(doc,async()=>{throw failure(404);});
  await disabled.refresh();assert.equal(disabled.element.hidden,true);
});

test('ambiguous mutation requires fresh status and never displays upstream detail or replays',async()=>{
  let reads=0,writes=0,broken=true;
  const panel=createTelegramConnectionPanel(doc,async(action)=>{
    if(action==='status'){if(++reads>1&&broken)throw failure(503);return view();}
    writes++;throw failure(502);
  });
  await panel.refresh();credentials(panel);forms(panel)[0].submit();await tick();
  assert.equal(writes,1);
  assert.equal(forms(panel)[0].hidden,true);
  assert.ok(!text(panel).includes('PRIVATE_FIXTURE_DETAIL'));
  assert.match(text(panel),/Could not verify the connection/);
  credentials(panel);forms(panel)[0].submit();await tick();assert.equal(writes,1);
  broken=false;button(panel,'Check Telegram connection').click();await tick();
  assert.equal(forms(panel)[0].hidden,false);
});

test('cancellation and insecure browser do not retain credentials',async()=>{
  const mock=fixture();
  const panel=createTelegramConnectionPanel(doc,mock.request);
  await panel.refresh();credentials(panel);forms(panel)[0].submit();await tick();
  button(panel,'Cancel').click();await tick();
  assert.deepEqual(mock.calls.slice(-2).map(x=>x.action),['cancel','status']);
  assert.equal(forms(panel)[0].hidden,false);
  const insecure=createTelegramConnectionPanel(doc,mock.request,{secure:false});
  await insecure.refresh();credentials(insecure);forms(insecure)[0].submit();await tick();
  assert.equal(forms(insecure)[0].hidden,true);
  assert.equal(mock.calls.filter(c=>c.action==='start').length,1);
});

test('all native Telegram strings are in the existing Hebrew catalog',()=>{
  const source=readFileSync(new URL('../src/telegram-connection.mjs',import.meta.url),'utf8');
  const catalog=JSON.parse(readFileSync(new URL('../l10n/he.json',import.meta.url),'utf8'));
  for(const match of source.matchAll(/t\('downloader_bridge', '([^']+)'\)/g))
    assert.equal(typeof catalog.translations[match[1]],'string',match[1]);
});
