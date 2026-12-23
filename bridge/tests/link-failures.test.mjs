import test from 'node:test';
import assert from 'node:assert/strict';
import {filesJobRequest,isTelegramSource} from '../src/files-dialog-payload.mjs';
import {readFileSync} from 'node:fs';
import {
  showLinkDialog, isValidSourceLink, classifyLinkFailure, linkFailureMessage,
} from '../src/link-first-dialog.mjs';

const dialogSource=readFileSync(new URL('../src/link-first-dialog.mjs',import.meta.url),'utf8');
const bridgeSource=readFileSync(new URL('../src/bridge.ts',import.meta.url),'utf8');

function fakeDocument() {
  function createElement(tagName) {
    const classNames=new Set();
    return {
      tagName, children: [], hidden: false, textContent: '',
      classList: {
        add(...names) { for(const name of names)classNames.add(name); },
        remove(...names) { for(const name of names)classNames.delete(name); },
        toggle(name,force) {
          const present=force===undefined ? !classNames.has(name) : Boolean(force);
          if(present)classNames.add(name);
          else classNames.delete(name);
          return present;
        },
      },
      append(...items) { this.children.push(...items); },
      replaceChildren(...items) { this.children = items; },
      setAttribute() {},
      addEventListener() {},
      querySelector() { return null; },
      showModal() {},
      focus() {},
      remove() {},
    };
  }
  return {createElement, createTextNode:text=>({textContent:text}), body: createElement('body'), documentElement:{lang:'en'}};
}

async function detectedDialog(link, preview) {
  const previous=globalThis.document;
  const previousStyle=globalThis.getComputedStyle;
  globalThis.document=fakeDocument();
  globalThis.getComputedStyle=()=>({direction:'ltr'});
  try {
    const dialog=showLinkDialog({
      folder: null, suggested: link,
      api: (path,method,body) => path === '/settings'
        ? Promise.resolve({default_video_quality:'best', default_audio_quality:'best'})
        : preview(path,method,body),
      notify: () => { throw new Error('Unexpected toast'); },
      queued: () => { throw new Error('Unexpected job'); },
    });
    // The detection starts immediately for a supplied link.
    await new Promise(resolve => setImmediate(resolve));
    const [, status, connectionHelp, details, buttons]=dialog.children[0].children;
    const [cancel, download]=buttons.children;
    return {status, details, buttons, cancel, download};
  } finally {
    globalThis.document=previous;
    if(previousStyle===undefined)delete globalThis.getComputedStyle;
    else globalThis.getComputedStyle=previousStyle;
  }
}

test('malformed URL is classified before requesting Core', () => {
  for (const bad of [
    'example.com/video', 'not a link', 'https:example.com', 'https://',
    'ftp://example.com/video', 'https://user:secret@example.org/file',
  ]) {
    assert.equal(isValidSourceLink(bad),false,bad);
    assert.equal(classifyLinkFailure(bad,{httpStatus:422}),'malformed',bad);
  }
  assert.equal(isValidSourceLink('https://example.org/video'),true);
  assert.equal(isValidSourceLink('http://example.org/video'),true);
  assert.equal(isValidSourceLink('magnet:?xt=urn:btih:12345'),true);
  assert.equal(linkFailureMessage('malformed'),'Paste a valid HTTP(S) link or magnet URI.');
});

test('HTTP status and extractor text alone cannot prove a failure reason', () => {
  const cases=[
    // Core's generic 422 does not identify whether an extractor claims a host.
    ['https://no-claimed-engine.example/video', {httpStatus:422}],
    // A gateway 404 can mean a missing route, not a source-item 404.
    ['https://supported.example/deleted', {httpStatus:404}],
    // A successful HTTP page is not necessarily an inspectable media item.
    ['https://example.org/about', {httpStatus:422}],
    ['https://supported.example/video', {httpStatus:502}],
    ['https://supported.example/video', new Error('PRIVATE_RAW_ENGINE_ERROR')],
    ['https://supported.example/video', null],
  ];
  for (const [link, signal] of cases)
    assert.equal(classifyLinkFailure(link,signal),'could_not_check',link);
  assert.equal(linkFailureMessage('could_not_check'),'Could not check this link. Try again.');
});

for (const [reasonCode, expected, message] of [
  ['malformed_link', 'malformed', 'Paste a valid HTTP(S) link or magnet URI.'],
  ['unsupported_domain', 'unsupported_domain', 'This link is not supported. Try a direct file link or another media link.'],
  ['item_not_found', 'item_not_found', 'This link no longer exists. It may have been deleted or made private.'],
  ['not_media', 'not_media', 'Nothing downloadable was found at this link. Ordinary web pages cannot be downloaded here.'],
  ['could_not_check', 'could_not_check', 'Could not check this link. Try again.'],
]) {
  test(`reason_code ${reasonCode} produces only its corresponding explanation`, () => {
    const error=Object.assign(new Error('PRIVATE_RAW_ENGINE_ERROR'),{reasonCode,httpStatus:422});
    const reason=classifyLinkFailure('https://example.org/video',error);
    assert.equal(reason,expected);
    assert.equal(linkFailureMessage(reason),message);
  });
}

test('an absent reason_code falls back to could-not-check', () => {
  assert.equal(classifyLinkFailure('https://example.org/video',{httpStatus:422}),'could_not_check');
});
test('an unknown reason_code falls back to could-not-check', () => {
  assert.equal(classifyLinkFailure('https://example.org/video',
    {httpStatus:422,reasonCode:'PRIVATE_UNKNOWN_CLASS'}),'could_not_check');
});

test('malformed pasted text displays one explanation, without a second card', async () => {
  const {status,details,buttons,download}=await detectedDialog('not a URL',() => {
    throw new Error('Preview must not run for malformed input');
  });
  assert.equal(status.textContent,'Paste a valid HTTP(S) link or magnet URI.');
  assert.equal(status.hidden,false);
  assert.equal(details.hidden,true);
  assert.equal(details.children.length,0);
  assert.equal(buttons.hidden,false);
  assert.equal(download.hidden,true);
});

test('SoundCloud unsupported-domain code shows exactly one line without raw extractor text', async () => {
  const error=Object.assign(new Error('PRIVATE_RAW_ENGINE_ERROR: SoundCloud internal details'),
    {httpStatus:422,reasonCode:'unsupported_domain'});
  const {status,details,buttons,download}=await detectedDialog(
    'https://soundcloud.com/artist/deleted-track',() => Promise.reject(error),
  );
  assert.equal(status.textContent,'This link is not supported. Try a direct file link or another media link.');
  assert.equal(status.hidden,false);
  assert.equal(details.hidden,true);
  assert.equal(details.children.length,0);
  assert.equal(buttons.hidden,false);
  assert.equal(download.hidden,true);
  assert.doesNotMatch(status.textContent,/PRIVATE_RAW_ENGINE_ERROR|SoundCloud|Could not check/);
  assert.doesNotMatch(dialogSource,/Unsupported or unrecognized link/);
});

test('a failed check without a code shows only the retryable line', async () => {
  const error=Object.assign(new Error('PRIVATE_RAW_ENGINE_ERROR'),{httpStatus:422});
  const {status,details,buttons,download}=await detectedDialog(
    'https://soundcloud.com/artist/deleted-track',() => Promise.reject(error),
  );
  assert.equal(status.textContent,'Could not check this link. Try again.');
  assert.equal(status.hidden,false);
  assert.equal(details.hidden,true);
  assert.equal(details.children.length,0);
  assert.equal(buttons.hidden,false);
  assert.equal(download.hidden,true);
  assert.doesNotMatch(status.textContent,/PRIVATE_RAW_ENGINE_ERROR|not supported/);
});

test('an ambiguous successful preview cannot be relabeled as unsupported or not-media', async () => {
  const {status,details}=await detectedDialog('https://example.org/ordinary-page',
    () => Promise.resolve({kind:'unknown'}));
  assert.equal(status.textContent,'Could not check this link. Try again.');
  assert.equal(details.hidden,true);
  assert.equal(details.children.length,0);
});

test('failed HEAD still shows direct-file form with explicitly unverified metadata', async () => {
  const {status,details,buttons,download}=await detectedDialog('https://example.org/archive.zip',
    () => Promise.reject(Object.assign(new Error('RAW_404_SOURCE'),{httpStatus:404})));
  assert.equal(status.textContent,"We have not confirmed this file's type or size. Review the filename before downloading.");
  assert.equal(details.hidden,false);
  assert.equal(details.children[0].textContent,'Direct file');
  assert.equal(details.children[1].textContent,'Name: archive.zip');
  assert.equal(details.children[2].textContent,'Type: Unverified direct file');
  assert.equal(buttons.hidden,false);
  assert.equal(download.hidden,false);
  assert.doesNotMatch(status.textContent,/RAW_404_SOURCE/);
});

test('verified direct-file result has no status line', async () => {
  const {status}=await detectedDialog('https://example.org/book.pdf',
    () => Promise.resolve({kind:'direct',filename:'book.pdf',mime:'application/pdf',size:128}));
  assert.equal(status.textContent,'');
  assert.equal(status.hidden,true);
});

test('signed direct HEAD metadata renders actual observed name, MIME and size', async () => {
  const calls=[];
  const {status,details,buttons,download}=await detectedDialog('https://example.org/download.zip',
    path => {
      calls.push(path);
      return Promise.resolve({filename:'verified.zip',mime:'application/zip',size:128});
    });
  assert.deepEqual(calls,['/direct-metadata']);
  assert.equal(status.hidden,true);
  assert.equal(details.children[1].textContent,'Name: verified.zip');
  assert.equal(details.children[2].textContent,'Type: application/zip');
  assert.equal(details.children[3].textContent,'Size: 128 B');
  assert.equal(buttons.hidden,false);
  assert.equal(download.hidden,false);
});

test('a direct-looking URL serving HTML disables download and shows no fabricated file', async () => {
  const calls=[];
  const {status,details,buttons,download}=await detectedDialog('https://example.org/download.zip',
    path => {
      calls.push(path);
      return Promise.resolve({filename:null,mime:'text/html',size:123});
    });
  assert.deepEqual(calls,['/direct-metadata']);
  assert.equal(status.textContent,'This address returns a web page, not a downloadable file.');
  assert.equal(details.children[0].textContent,'Not a direct file');
  assert.equal(buttons.hidden,false);
  assert.equal(download.hidden,true);
});

test('bridge preserves structured preview HTTP status, not a raw Core error message', () => {
  assert.match(bridgeSource,/if \(path === '\/media-preview'\)/);
  assert.match(bridgeSource,/failure\.httpStatus = res\.status/);
  assert.match(bridgeSource,/detail\?\.reason_code/);
  assert.match(bridgeSource,/failure\.reasonCode = reasonCode/);
  assert.match(bridgeSource,/throw failure;/);
  assert.match(dialogSource,/classifyLinkFailure\(value,error\)/);
  assert.doesNotMatch(dialogSource,/message\(error\.message\)|message\(error instanceof Error/);
});

test('Telegram routing hint recognizes only official HTTPS hosts, not lookalikes',()=>{
  for(const url of ['https://t.me/fixture_channel/123','https://telegram.me/c/123456789/123','https://www.t.me/s/fixture_channel/123']){
    assert.equal(isTelegramSource(url),true);
  }
  for(const url of ['http://t.me/fixture_channel/123','https://t.me.example.org/fixture_channel/123','https://user@t.me/fixture_channel/123','https://t.me:8443/fixture_channel/123']){
    assert.equal(isTelegramSource(url),false);
  }
});
test('signed Telegram eligibility admits original attachment without claiming metadata',async()=>{
  const calls=[];
  const result=await detectedDialog('https://t.me/fixture_channel/123',path=>{
    calls.push(path);
    if(path==='/telegram/connection/eligibility')return Promise.resolve({required:false});
    throw Error('Unexpected extractor');
  });
  assert.deepEqual(calls,['/telegram/connection/eligibility']);
  assert.equal(result.details.hidden,false);
  assert.equal(result.details.children[0].textContent,'Telegram post');
  assert.match(result.details.children[1].textContent,/type and size are checked/);
  assert.equal(result.buttons.hidden,false);
    assert.equal(result.download.hidden,false);
});
test('missing Telegram connection supplies only a contextual settings link and no submit',async()=>{
  const calls=[];
  const result=await detectedDialog('https://t.me/c/123456789/123',path=>{
    calls.push(path);
    if(path==='/telegram/connection/eligibility')return Promise.resolve({required:true});
    return Promise.reject(Object.assign(Error('no ordinary extractor'),{reasonCode:'unsupported_domain'}));
  });
  assert.equal(calls[0],'/telegram/connection/eligibility');
  assert.equal(calls.filter(path=>path==='/media-preview').length,2);
  assert.equal(result.details.hidden,true);
  assert.equal(result.buttons.hidden,false);
    assert.equal(result.download.hidden,true);
  assert.equal(result.status.hidden,false);
  assert.equal(result.status.children[1].href,'/settings/user/downloader#downloader-telegram-personal');
  assert.equal(result.status.children[1].textContent,'here');
});
test('disabled Telegram route preserves ordinary detection; malformed or unavailable replies do not offer admission',async()=>{
  const calls=[];
  await detectedDialog('https://t.me/fixture_channel/123',path=>{
    calls.push(path);
    if(path==='/telegram/connection/eligibility')return Promise.reject(Object.assign(Error('unavailable'),{httpStatus:404}));
    return Promise.reject(Object.assign(Error('unsupported'),{reasonCode:'unsupported_domain'}));
  });
  assert.equal(calls[0],'/telegram/connection/eligibility');
  assert.ok(calls.includes('/media-preview'));
  for(const failure of [{required:'false'},Object.assign(Error('private detail'),{httpStatus:503})]){
    const result=await detectedDialog('https://t.me/fixture_channel/123',path=>{
      if(path==='/telegram/connection/eligibility')
        return failure instanceof Error?Promise.reject(failure):Promise.resolve(failure);
      return Promise.reject(Error('ordinary check unavailable'));
    });
    assert.equal(result.buttons.hidden,false);
    assert.equal(result.download.hidden,true);
    assert.equal(result.status.textContent,'Could not check this link. Try again.');
  }
});
test('Telegram job uses default or explicit folder, never inferred media class or conversion settings',()=>{
  const url='https://t.me/fixture_channel/123';
  const id='8f07d4f4-e52a-4b70-892b-ced96dd9d000';
  assert.deepEqual(filesJobRequest(url,null,'best',false,{kind:'telegram'}),{url,engine:'telegram'});
  assert.deepEqual(filesJobRequest(url,'My Files','best',false,{kind:'telegram',submissionId:id}),{url,engine:'telegram',folder:'My Files',submission_id:id});
  for(const options of [{subtitles:true},{container:'mp4'},{selectedIndices:[1]},{extractor:'gallery-dl'},{submissionId:'wrong'}]){
    assert.throws(()=>filesJobRequest(url,null,'best',false,{kind:'telegram',...options}));
  }
  assert.throws(()=>filesJobRequest(url,null,'720',false,{kind:'telegram'}));
  assert.throws(()=>filesJobRequest(url,null,'best',true,{kind:'telegram'}));
});


test('a positive Telegram requirement never hides an active ordinary media result',async()=>{
  for(const eligibility of [{required:true},{required:'invalid'},Object.assign(Error('unavailable'),{httpStatus:503})]){
    const result=await detectedDialog('https://t.me/c/123456789/123',path=>{
      if(path==='/telegram/connection/eligibility')
        return eligibility instanceof Error?Promise.reject(eligibility):Promise.resolve(eligibility);
      if(path==='/media-preview')return Promise.resolve({
        kind:'video',title:'Available clip',formats:[{vcodec:'h264',acodec:'aac'}],
        subtitle_languages:[],entries:[],
      });
      return Promise.reject(Error('Unexpected request'));
    });
    assert.equal(result.details.hidden,false);
    assert.equal(result.buttons.hidden,false);
    assert.equal(result.download.hidden,false);
    assert.equal(result.status.hidden,true);
    assert.match(result.details.children[0].textContent,/Available clip/);
  }
});


test('original fallback preview negotiates capability and offers no conversion or item selector',async()=>{
  const calls=[];
  const source='https://www.instagram.com/p/ABC_123/';
  const result=await detectedDialog(source,(path,method,body)=>{
    calls.push({path,method,body});
    if(path==='/media-preview'&&body.engine!=='gallery-dl')
      return Promise.resolve({kind:'original',original_item_count:2});
    return Promise.reject(Error('no gallery listing'));
  });
  assert.equal(calls[0].body.allow_original_fallback,true);
  assert.equal(calls[1].body.engine,'gallery-dl');
  assert.equal(result.details.hidden,false);
  assert.equal(result.buttons.hidden,false);
    assert.equal(result.download.hidden,false);
  assert.equal(result.details.children[0].textContent,'Original attachments');
  assert.match(result.details.children[1].textContent,/All 2 items/);
  assert.equal(result.details.children.length,3);
  assert.deepEqual(filesJobRequest(source,null,'best',false,{kind:'original'}),{url:source,engine:'yt-dlp'});
  assert.deepEqual(filesJobRequest(source,'Folder','best',false,{kind:'original'}),{url:source,engine:'yt-dlp',folder:'Folder'});
  assert.throws(()=>filesJobRequest(source,null,'720',false,{kind:'original'}));
  assert.throws(()=>filesJobRequest(source,null,'best',false,{kind:'original',selectedIndices:[1]}));
});

test('invalid original preview count never offers a download',async()=>{
  for(const count of [0,21,'2',null]){
    const result=await detectedDialog('https://www.instagram.com/p/ABC_123/',(path,method,body)=>{
      if(path==='/media-preview'&&body.engine!=='gallery-dl')
        return Promise.resolve({kind:'original',original_item_count:count});
      return Promise.reject(Error('unavailable'));
    });
    assert.equal(result.details.hidden,true);
    assert.equal(result.buttons.hidden,false);
    assert.equal(result.download.hidden,true);
  }
});
