import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {downloadTitle,downloadStatus,downloadStatusDetail,downloadHistoryStatus,downloadProducerLabel,SKIPPED_DETAIL,downloadBubbleStatus,downloadSymbol,downloadAmount,pickerAmount,localizedNumber,localizedPercent,deliveredFilesQuery,localizedDateTime} from '../src/download-labels.mjs';

test('safe titles and statuses use human file labels rather than job IDs or URL tokens', () => {
  const raw = {id:'123',status:'downloading',url:'https://example.org/media/video.mp4?token=secret'};
  assert.equal(downloadTitle(raw),'video.mp4');
  assert.equal(downloadStatus(raw),'Downloading');
  assert.ok(!downloadTitle(raw).includes('secret'));
  const verified = {...raw,status:'completed',output_files:[{filename:'film.mp4',verified:true}]};
  assert.equal(downloadTitle(verified),'film.mp4');
  assert.equal(downloadStatus(verified),'Delivered ✓ Verified');
});
test('Files deep links require verified ownership and discard the WebDAV host', () => {
  const job = {id:'abc',status:'completed',owner_id:'alice',url:'https://example.net/media',
    output_files:[{filename:'film.mp4',verified:true,file_id:'431',
      path:'https://private-nc.example/remote.php/dav/files/alice/Downloads/abc/film.mp4'}]};
  assert.equal(deliveredFilesQuery(job),'?dir=%2FDownloads%2Fabc&openfile=431');
  assert.equal(deliveredFilesQuery({...job,owner_id:'bob'}),null);
  assert.equal(deliveredFilesQuery({...job,status:'failed'}),null);
  assert.equal(deliveredFilesQuery({...job,output_files:[{...job.output_files[0],verified:false}]}),null);
  assert.equal(deliveredFilesQuery({...job,output_files:[{...job.output_files[0],
    path:'https://user:password@private-nc.example/remote.php/dav/files/alice/Downloads/abc/film.mp4'}]}),null);
});

test('Widget statuses match the Core Download and Library job card', () => {
  const source={id:'job-1',engine:'yt-dlp',url:'https://example.org/watch/123',status:'queued'};
  assert.equal(downloadStatus(source),'Queued');
  assert.equal(downloadStatus({...source,status:'downloading',progress:{
    percent:62.2,speed_bytes_per_second:3145728,
  }}),'Downloading 62% · 3.0 MB/s');
  assert.equal(downloadStatus({...source,status:'paused'}),'Paused');
  assert.equal(downloadStatus({...source,status:'delivering'}),'Delivering to your destination');
  assert.equal(downloadStatus({...source,status:'failed',error:'Connection lost'}),'Failed — Connection lost');
  assert.equal(downloadStatus({...source,status:'cancelled'}),'Cancelled');
  assert.equal(downloadStatus({...source,status:'completed',output_files:[{verified:false}]}),
    'Completed — checking delivery');
  assert.equal(downloadStatus({...source,status:'completed',output_files:[{verified:true}]}),
    'Delivered ✓ Verified');
  assert.equal(downloadAmount(10*1024),'10 KB');
});

test('Content-type icons mirror Core card, without rewriting source filenames', () => {
  assert.equal(downloadSymbol({url:'https://example.org/video',engine:'yt-dlp'}),'▶');
  assert.equal(downloadSymbol({url:'https://example.org/music.mp3',engine:'generic'}),'♫');
  assert.equal(downloadSymbol({url:'https://example.org/gallery',engine:'gallery-dl'}),'▧');
  assert.equal(downloadSymbol({url:'https://example.org/file.zip',engine:'aria2c'}),'↓');
  assert.equal(downloadTitle({url:'https://example.org/file.zip',output_files:[
    {filename:'raw-original.zip',verified:false},
  ]}),'raw-original.zip');
});


test('Bubble subtitle shows downloading state and speed but not duplicate percent',()=>{
  const job={id:'job',url:'https://example.org/file',status:'downloading',
    progress:{percent:32,speed_bytes_per_second:17825792}};
  assert.equal(downloadStatus(job),'Downloading 32% · 17 MB/s');
  assert.equal(downloadBubbleStatus(job),'Downloading · 17 MB/s');
  assert.equal(downloadBubbleStatus({...job,status:'queued'}),'Queued');
});

test('complete downloading messages share one formatter and preserve unknown progress',()=>{
  const base={id:'fixture',url:'https://example.org/file',status:'downloading'};
  const examples=[
    [{},'Downloading','Downloading'],
    [{percent:null},'Downloading','Downloading'],
    [{percent:null,speed_bytes_per_second:3145728},'Downloading · 3.0 MB/s','Downloading · 3.0 MB/s'],
    [{percent:0},'Downloading 0%','Downloading'],
    [{percent:62.2},'Downloading 62%','Downloading'],
    [{speed_bytes_per_second:3145728},'Downloading · 3.0 MB/s','Downloading · 3.0 MB/s'],
    [{percent:62.2,speed_bytes_per_second:3145728},'Downloading 62% · 3.0 MB/s','Downloading · 3.0 MB/s'],
    [{percent:125,speed_bytes_per_second:Infinity},'Downloading 100%','Downloading'],
    [{percent:-9,speed_bytes_per_second:-1},'Downloading 0%','Downloading'],
    [{percent:NaN,speed_bytes_per_second:0},'Downloading','Downloading'],
  ];
  for(const [progress,full,bubble] of examples){
    const job={...base,progress};
    assert.equal(downloadStatus(job),full);
    assert.equal(downloadStatusDetail(job),full);
    assert.equal(downloadBubbleStatus(job),bubble);
  }
});

test('Hebrew complete progress messages use named placeholders and localized units',()=>{
  const catalog=JSON.parse(readFileSync(new URL('../l10n/he.json',import.meta.url),'utf8')).translations;
  const previous=globalThis.t;
  try {
    globalThis.t=(app,key,replacements={})=>{
      assert.equal(app,'downloader_bridge');
      assert.ok(Object.hasOwn(catalog,key),key);
      return catalog[key].replace(/\{(\w+)\}/g,(_,name)=>String(replacements[name]));
    };
    const job={id:'fixture',url:'https://example.org/file',status:'downloading'};
    const cases=[
      [{},'בהורדה','בהורדה'],
      [{percent:62.2},'בהורדה 62%','בהורדה'],
      [{speed_bytes_per_second:3145728},'בהורדה · 3.0 מ״ב לשנייה','בהורדה · 3.0 מ״ב לשנייה'],
      [{percent:62.2,speed_bytes_per_second:3145728},'בהורדה 62% · 3.0 מ״ב לשנייה','בהורדה · 3.0 מ״ב לשנייה'],
    ];
    for(const [progress,full,bubble] of cases){
      assert.equal(downloadStatus({...job,progress}),full);
      assert.equal(downloadBubbleStatus({...job,progress}),bubble);
    }
  } finally {
    if(previous===undefined)delete globalThis.t;
    else globalThis.t=previous;
  }
});

test('regional locale controls numerals, percentage and both byte display policies',()=>{
  const previous=globalThis.OC;
  try {
    globalThis.OC={getLocale:()=> 'de_DE'};
    assert.equal(localizedNumber(1234),'1.234');
    assert.equal(localizedPercent(62.2),'62\u00a0%');
    assert.equal(downloadAmount(3*1024**2),'3,0 MB');
    assert.equal(pickerAmount(1536),'1,5 KiB');
    assert.equal(pickerAmount(3*1024**2),'3,0 MiB');
    assert.equal(downloadAmount(1024**4),'1,0 TB');
    assert.equal(downloadAmount(null),'—');
    assert.equal(downloadAmount(-1),'—');
    assert.equal(pickerAmount(-1),'Size not available');
    assert.equal(pickerAmount(1.5),'Size not available');
    const job={url:'https://example.org/a',status:'downloading',progress:{percent:62.2,speed_bytes_per_second:3145728}};
    assert.equal(downloadStatus(job),'Downloading 62\u00a0% · 3,0 MB/s');
    assert.equal(downloadBubbleStatus(job),'Downloading · 3,0 MB/s');
    globalThis.OC={getLocale:()=> 'ar_EG'};
    assert.equal(localizedNumber(1234),'١٬٢٣٤');
    assert.equal(downloadAmount(3*1024**2),'٣٫٠ MB');
    assert.equal(localizedPercent(62.2),new Intl.NumberFormat('ar-EG',{style:'percent',maximumFractionDigits:0}).format(.622));
    globalThis.OC={getLocale:()=> 'invalid_locale_!'};
    assert.equal(downloadAmount(3*1024**2),'3.0 MB');
  } finally {
    if(previous===undefined)delete globalThis.OC;
    else globalThis.OC=previous;
  }
});

test('durable skipped state is terminal and never claims delivered output', () => {
  const job={id:'collision',status:'skipped',owner_id:'alice',url:'https://example.org/media.mp4',
    output_files:[{filename:'media.mp4',verified:false,skipped:true,skip_reason:'exists'}]};
  assert.equal(downloadStatus(job),'Skipped');
  assert.equal(downloadBubbleStatus(job),'Skipped');
  assert.equal(downloadStatusDetail(job),SKIPPED_DETAIL);
  assert.equal(downloadStatus(JSON.parse(JSON.stringify(job))),'Skipped');
  assert.equal(deliveredFilesQuery(job),null);
  assert.doesNotMatch(downloadStatus(job),/checking delivery/i);
  assert.equal(downloadStatus({...job,status:'completed',output_files:[{verified:true}]}),'Delivered ✓ Verified');
});

test('known intermediate states and skipped details follow the active catalog',()=>{
  const catalog=JSON.parse(readFileSync(new URL('../l10n/he.json',import.meta.url),'utf8')).translations;
  const previous=globalThis.t;
  try {
    globalThis.t=(app,key,replacements={})=>{
      assert.equal(app,'downloader_bridge');
      assert.ok(Object.hasOwn(catalog,key),key);
      return catalog[key].replace(/\{(\w+)\}/g,(_,name)=>String(replacements[name]));
    };
    const job={url:'https://example.org/file',status:'starting'};
    for(const [status,label] of [['starting','Starting'],['extracting','Extracting'],['post-processing','Post-processing']])
      assert.equal(downloadStatus({...job,status}),catalog[label]);
    assert.equal(downloadStatus({...job,status:'future-state'}),catalog['Unknown status: {status}'].replace('{status}','future-state'));
    assert.equal(downloadStatusDetail({...job,status:'skipped'}),catalog[SKIPPED_DETAIL]);
  } finally {if(previous===undefined)delete globalThis.t;else globalThis.t=previous;}
});

test('provenance timestamps follow the Nextcloud regional locale with invalid-date fallback',()=>{
  const previous=globalThis.OC;
  try {
    const instant='2024-10-27T13:05:00.000Z';
    globalThis.OC={getLocale:()=> 'en_US'};
    assert.equal(localizedDateTime(instant),new Date(instant).toLocaleString('en-US'));
    globalThis.OC={getLocale:()=> 'de_DE'};
    assert.equal(localizedDateTime(instant),new Date(instant).toLocaleString('de-DE'));
    assert.notEqual(localizedDateTime(instant),localizedDateTime('2024-10-27T13:06:00.000Z'));
    globalThis.OC={getLocale:()=> 'he_IL'};
    assert.equal(localizedDateTime(instant),new Date(instant).toLocaleString('he-IL'));
    globalThis.OC={getLocale:()=> 'invalid_locale_!'};
    assert.equal(localizedDateTime(instant),new Date(instant).toLocaleString('en-US'));
    for (const invalid of ['not-a-date',null,undefined,'']) assert.equal(localizedDateTime(invalid),'');
  } finally {
    if(previous===undefined)delete globalThis.OC;
    else globalThis.OC=previous;
  }
});


test('alternate producer attribution is backward compatible and never substitutes job state',()=>{
  const base={id:'fallback',url:'https://example.org/post',engine:'yt-dlp',status:'completed',
    output_files:[{verified:true}]};
  assert.equal(downloadHistoryStatus(base),'Delivered ✓ Verified');
  assert.equal(downloadProducerLabel({...base,output_engine:'yt-dlp'}),null);
  for(const producer of [undefined,null,{},'unknown','https://private.invalid/token']) {
    assert.equal(downloadProducerLabel({...base,output_engine:producer}),null);
  }
  for(const engine of ['cobalt','you-get']){
    const job={...base,output_engine:engine};
    assert.equal(downloadStatus(job),'Delivered ✓ Verified');
    assert.equal(downloadHistoryStatus(job),'Delivered ✓ Verified · Downloaded with '+engine);
    assert.equal(downloadStatusDetail(job),downloadHistoryStatus(job));
  }
  const failed={...base,status:'failed',error:'Delivery failed',output_engine:'cobalt'};
  assert.equal(downloadStatus(failed),'Failed — Delivery failed');
  assert.equal(downloadStatusDetail(failed),'Failed — Delivery failed · Downloaded with cobalt');
});

test('Hebrew producer attribution uses the registered placeholder translation',()=>{
  const catalog=JSON.parse(readFileSync(new URL('../l10n/he.json',import.meta.url),'utf8')).translations;
  const previous=globalThis.t;
  try {
    globalThis.t=(app,key,replacements={})=>catalog[key].replace(/\{(\w+)\}/g,(_,name)=>String(replacements[name]));
    assert.equal(downloadProducerLabel({engine:'yt-dlp',output_engine:'cobalt'}),'הורד באמצעות cobalt');
  } finally {
    if(previous===undefined)delete globalThis.t; else globalThis.t=previous;
  }
});


test('service lifecycle phases supplement, never replace terminal or paused job states',()=>{
  const base={url:'https://example.org/post',engine:'yt-dlp',status:'downloading',progress:{phase:'starting_service',service:'cobalt'}};
  assert.equal(downloadStatus(base),'Starting cobalt service…');
  assert.equal(downloadBubbleStatus(base),'Starting cobalt service…');
  assert.equal(downloadHistoryStatus(base),'Starting cobalt service…');
  const stop={...base,progress:{phase:'stopping_service',service:'pyload'}};
  assert.equal(downloadStatus(stop),'Stopping pyLoad service…');
  for(const [status,label] of [['completed','Completed — checking delivery'],['failed','Failed — Check the log and try again'],['cancelled','Cancelled'],['skipped','Skipped'],['paused','Paused'],['delivering','Delivering to your destination']]){
    assert.equal(downloadStatus({...stop,status}),label);
    assert.equal(downloadBubbleStatus({...stop,status}),label);
  }
  assert.equal(downloadStatus({...base,progress:{phase:'starting_service',service:'https://private.invalid/token'}}),'Downloading');
  assert.equal(downloadStatus({...base,progress:{phase:'unknown',service:'cobalt',percent:25}}),'Downloading 25%');
  assert.equal(downloadProducerLabel({engine:'you-get',output_engine:'yt-dlp'}),'Downloaded with yt-dlp');
});

test('Hebrew service lifecycle labels retain the service name',()=>{
  const catalog=JSON.parse(readFileSync(new URL('../l10n/he.json',import.meta.url),'utf8')).translations;
  const previous=globalThis.t;
  try {
    globalThis.t=(app,key,replacements={})=>catalog[key].replace(/\{(\w+)\}/g,(_,name)=>String(replacements[name]));
    assert.equal(downloadBubbleStatus({status:'downloading',progress:{phase:'starting_service',service:'cobalt'}}),'מפעיל את השירות cobalt…');
    assert.equal(downloadStatus({status:'starting',progress:{phase:'stopping_service',service:'pyload'}}),'עוצר את השירות pyLoad…');
  } finally {if(previous===undefined)delete globalThis.t;else globalThis.t=previous;}
});


test('manual verification wait is shown as actionable, not unknown or downloading',()=>{
  const job={url:'https://example.org/file',engine:'pyload',status:'captcha-waiting',
    progress:{phase:'starting_service',service:'pyload',percent:42}};
  for(const label of [downloadStatus, downloadBubbleStatus, downloadHistoryStatus, downloadStatusDetail])
    assert.equal(label(job),'Waiting for manual verification');
  const catalog=JSON.parse(readFileSync(new URL('../l10n/he.json',import.meta.url),'utf8')).translations;
  const previous=globalThis.t;
  try {
    globalThis.t=(app,key)=>catalog[key];
    assert.equal(downloadStatus(job),'ממתין לאימות ידני');
  } finally {if(previous===undefined)delete globalThis.t;else globalThis.t=previous;}
});
