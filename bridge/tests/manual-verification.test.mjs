import test from 'node:test';
import assert from 'node:assert/strict';
import {verificationSeconds,verificationTimeLabel,downloadStatus} from '../src/download-labels.mjs';
import {parseManualTask} from '../src/manual-verification.mjs';

test('Unix deadline is finite, rounded up, and clamps to zero',()=>{
  const job={status:'captcha-waiting',progress:{verification_expires_at:100.1}};
  assert.equal(verificationSeconds(job,99000),2);
  assert.equal(verificationSeconds(job,101000),0);
  assert.equal(verificationSeconds({progress:{verification_expires_at:'100'}},0),null);
  assert.equal(verificationSeconds({progress:{verification_expires_at:Infinity}},0),null);
  assert.match(verificationTimeLabel(0),/expired/);
  assert.match(downloadStatus({status:'captcha-waiting',progress:{verification_expires_at:1}}),/expired/);
  assert.equal(downloadStatus({status:'captcha-waiting'}),'Waiting for manual verification');
  assert.equal(downloadStatus({status:'completed',progress:{verification_expires_at:1}}),'Completed — checking delivery');
});

test('manual challenge only accepts bounded signed-gateway image formats and current IDs',()=>{
  const raw={verification_id:'c'.repeat(32),image_mime:'image/png',image_base64:'aGVsbG8=',seconds_remaining:60};
  assert.deepEqual(parseManualTask(raw),{id:raw.verification_id,src:'data:image/png;base64,aGVsbG8=',seconds:60});
  for(const update of [{image_mime:'image/svg+xml'},{image_base64:'https://example.org/a'},
    {image_base64:'a'.repeat(131076)},{image_base64:'a'},{verification_id:'wrong'},
    {seconds_remaining:0},{seconds_remaining:3601},{seconds_remaining:'60'}]){
    assert.equal(parseManualTask({...raw,...update}),null);
  }
});

test('interactive handoff accepts only the bounded plain-text choice contract',()=>{
  const raw={verification_id:'c'.repeat(32),kind:'interactive',seconds_remaining:60,
    prompt:'Choose the second fixture label.',choices:['First','Second']};
  assert.deepEqual(parseManualTask(raw),{id:raw.verification_id,seconds:60,prompt:raw.prompt,choices:raw.choices});
  for(const update of [{url:'https://example.test/'},{choices:['Same','Same']},
    {prompt:'hidden\u202e control'},{choices:['Only choice']},{kind:'invisible'}]){
    assert.equal(parseManualTask({...raw,...update}),null);
  }
});
