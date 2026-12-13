import assert from 'node:assert/strict';
import test from 'node:test';
import {createBackgroundServicePanel,parseServiceSettings,SERVICE_MODES} from '../src/background-services.mjs';

class Element {
  constructor(tagName){this.tagName=tagName;this.children=[];this.attrs={};this.events={};this.textContent='';this.hidden=false;this.disabled=false;}
  append(...nodes){this.children.push(...nodes);}
  setAttribute(name,value){this.attrs[name]=value;}
  addEventListener(name,fn){this.events[name]=fn;}
  click(){if(!this.disabled)this.events.click?.();}
}
const doc={createElement:tag=>new Element(tag)};
const all=node=>[node,...node.children.flatMap(all)];
const buttons=panel=>all(panel.element).filter(n=>n.attrs['aria-pressed']!==undefined);
const response=(engine,mode='off',state='stopped',service_error=null,activation_available=true)=>({engine,settings:{mode},state,service_error,activation_available});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const fail=status=>Object.assign(new Error('private upstream text'),{status});

test('both valid admin replies reveal all three choices, initially off',async()=>{
  const panel=createBackgroundServicePanel(doc,async engine=>response(engine));
  assert.equal(panel.element.hidden,true);assert.ok(buttons(panel).every(b=>b.disabled));
  await panel.refresh();
  assert.equal(panel.element.hidden,false);
  assert.deepEqual(SERVICE_MODES,['off','always','on-demand']);
  assert.deepEqual(buttons(panel).map(b=>b.attrs['aria-pressed']),['true','false','false','true','false','false']);
  assert.ok(buttons(panel).every(b=>!b.disabled));
});

test('401/403 or old/malformed Core hides controls and never writes',async()=>{
  for(const error of [fail(401),fail(403),fail(502)]){
    let writes=0;
    const panel=createBackgroundServicePanel(doc,async(engine,method)=>{
      if(method==='PUT')writes++;
      if(engine==='cobalt')throw error;
      return response(engine);
    });
    await panel.refresh();buttons(panel)[1].click();await tick();
    assert.equal(panel.element.hidden,true);assert.equal(writes,0);
  }
  for(const bad of [{settings:{enabled:true}},response('cobalt'),response('pyload',true),response('pyload','off','unknown')]){
    assert.throws(()=>parseServiceSettings(bad,'pyload'));
  }
});

test('mode write uses exact payload and disables overlap until verified',async()=>{
  const calls=[];let resolve;
  const panel=createBackgroundServicePanel(doc,async(engine,method,body)=>{
    calls.push({engine,method,body});
    if(method==='PUT')return new Promise(r=>{resolve=r;});
    return response(engine);
  });
  await panel.refresh();buttons(panel)[2].click();await tick();
  buttons(panel)[4].click();void panel.refresh();
  assert.equal(calls.length,3);assert.ok(buttons(panel).every(b=>b.disabled));
  assert.deepEqual(calls[2],{engine:'pyload',method:'PUT',body:{settings:{mode:'on-demand'}}});
  resolve(response('pyload','on-demand','running'));await tick();
  assert.equal(buttons(panel)[2].attrs['aria-pressed'],'true');
});

test('ambiguous writes require refresh, and raw errors never render',async()=>{
  let failed=true,writes=0;
  const panel=createBackgroundServicePanel(doc,async(engine,method,body)=>{
    if(method==='PUT'){writes++;if(failed)throw fail(500);return response(engine,body.settings.mode);}
    return response(engine,'off','stopped','private upstream detail');
  });
  await panel.refresh();buttons(panel)[1].click();await tick();
  assert.ok(buttons(panel).slice(0,3).every(b=>b.disabled));
  buttons(panel)[1].click();assert.equal(writes,1);
  assert.ok(!all(panel.element).map(n=>n.textContent).join(' ').includes('private upstream'));
  failed=false;await panel.refresh();buttons(panel)[1].click();await tick();
  assert.equal(writes,2);
  assert.equal(buttons(panel)[1].attrs['aria-pressed'],'true');
});

test('authorization revocation hides an already visible panel',async()=>{
  let revoked=false;
  const panel=createBackgroundServicePanel(doc,async engine=>{if(revoked)throw fail(403);return response(engine);});
  await panel.refresh();revoked=true;await panel.refresh();
  assert.equal(panel.element.hidden,true);assert.ok(buttons(panel).every(b=>b.disabled));
});


test('unavailable or older Core permits Off only, never activation',async()=>{
  for(const explicit of [false,undefined]){
    const writes=[];
    const panel=createBackgroundServicePanel(doc,async(engine,method,body)=>{
      if(method==='PUT'){writes.push(body);return response(engine,'off','stopped',null,false);}
      const reply=response(engine,'always','stopped',null,false);
      if(explicit===undefined)delete reply.activation_available;
      return reply;
    });
    await panel.refresh();
    assert.equal(panel.element.hidden,false);
    assert.deepEqual(buttons(panel).map(b=>b.disabled),[false,true,true,false,true,true]);
    buttons(panel)[2].click();await tick();assert.equal(writes.length,0);
    buttons(panel)[0].click();await tick();assert.deepEqual(writes,[{settings:{mode:'off'}}]);
  }
});
