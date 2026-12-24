import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {SKIPPED_DETAIL, recordingCanStop, downloadStatus, downloadBubbleStatus} from '../src/download-labels.mjs';
import {filesJobRequest, selectedMediaFormat, playlistIndices, mediaPlaylistIndices} from '../src/files-dialog-payload.mjs';
import {classifyPreview, looksLikeDirectFile, recordingPreview, audioPlaylistPreview, bbdownPlaylistPreview, bbdownAvailable, chooseFiltered, previewRows, previewMeta,
  appendPreviewPage, localizedPreviewDate, galleryPreviewIsSelectable, selectedGalleryIdentities, torrentRows, torrentMatches, torrentTree, torrentSelectedBytes,
  shouldDisableSubtitleLanguage, directImageThumbnail, isBackdropClick, linkActionsVisible} from '../src/link-first-dialog.mjs';

const source=readFileSync(new URL('../src/bridge.ts',import.meta.url),'utf8');
const dialog=readFileSync(new URL('../src/link-first-dialog.mjs',import.meta.url),'utf8');

test('folder and owner default are preserved without preset references',()=>{
  assert.deepEqual(filesJobRequest('https://example.org/video','Movies'),{
    url:'https://example.org/video',engine:'auto',content_type:'video',folder:'Movies',
  });
  assert.deepEqual(filesJobRequest('https://example.org/file',null),{
    url:'https://example.org/file',engine:'auto',content_type:'video',
  });
  assert.doesNotMatch(dialog,/preset_id|default_preset|presetEngine/);
  assert.match(source,/showLinkDialog\(\{folder, suggested, api, notify,/);
  assert.doesNotMatch(source,/window\.alert\(/);
});

test('link step has no Download control until detection, and signed Core preview is bounded',()=>{
  assert.match(dialog,/const line = e\('div', '', 'dl-link-line'\)/);
  assert.match(dialog,/spinner\.hidden=false/);
  assert.match(dialog,/url\.addEventListener\('input',schedule\)/);
  assert.match(dialog,/setTimeout\(\(\)=>\{void detect\(url\.value\);\},220\)/);
  assert.match(dialog,/download\.hidden=true/);
  assert.match(dialog,/buttons\.hidden=!linkActionsVisible\(\[url\.value\]\)/);
  assert.match(dialog,/max_entries:PAGE/);
  assert.match(dialog,/max_entries:PAGE,offset:next/);
  assert.match(dialog,/const download=e\('button',t\('downloader_bridge', 'Download'\),'dl-primary'\)/);
  assert.doesNotMatch(dialog,/e\('button','Confirm'/);
  assert.match(dialog,/await api\('\/jobs','POST',body\)/);
});

test('single-video quality, audio/music, subtitles and original container map correctly',()=>{
  assert.equal(selectedMediaFormat(),null);
  assert.equal(selectedMediaFormat('128',true),'bestaudio[abr<=128]');
  assert.equal(selectedMediaFormat('720'), 'bestvideo[height<=720]+bestaudio/best[height<=720]');
  assert.match(selectedMediaFormat('720',false,'mp4'),/ext=mp4/);
  assert.match(selectedMediaFormat('best',true,'m4a'),/ext=m4a/);
  assert.deepEqual(filesJobRequest('https://example.org/video',null,'best',false,{kind:'video'}),{
    url:'https://example.org/video',engine:'yt-dlp',content_type:'video',
  });
  const subs=filesJobRequest('https://example.org/video','Films','720',false,{
    kind:'video', subtitles:true,subtitleLanguage:'en',
  });
  assert.equal(subs.overrides.write_subtitles,true);
  assert.equal(subs.overrides.subtitles_lang,'en');
  assert.match(dialog,/subtitleLanguage\.disabled=true/);
  assert.match(dialog,/subtitles\.checked=false/);
  assert.match(dialog,/\['original',t\('downloader_bridge', 'Original format'\)\]/);
});


test('playlist all-selected maps to one yt-dlp job and bounded item indices',()=>{
  assert.equal(playlistIndices([3,1,2,2]),'1,2,3');
  assert.deepEqual(filesJobRequest('https://example.org/list','Folder','best',false,{
    kind:'playlist',selectedIndices:[1,3],
  }),{
    url:'https://example.org/list',engine:'yt-dlp',content_type:'video',folder:'Folder',
    overrides:{allow_playlist:true,playlist_items:'1,3'},
  });
  assert.throws(()=>playlistIndices([]),/Select at least/);
  assert.match(dialog,/for\(const row of choices\)selected\.add\(row\.index\)/);
  assert.equal(playlistIndices(Array.from({length:115},(_,i)=>i+1)),'1-115');
  assert.match(dialog,/playlistAutoSelect/);
});

test('verified Bilibili playlist maps only bounded selected parts to BBDown',()=>{
  const url='https://www.bilibili.com/video/BV1UT4y1Q7GV/';
  const preview={kind:'playlist',extractor:'BiliBili',bbdown_engine:'bbdown',entries:[{index:1},{index:2}]};
  assert.equal(bbdownPlaylistPreview(preview),true);
  assert.equal(bbdownPlaylistPreview({...preview,bbdown_engine:null}),false);
  assert.equal(bbdownPlaylistPreview({...preview,entries:[{index:10000}]}),false);
  assert.equal(bbdownAvailable([{name:'bbdown',installed:true,enabled:true,available:true}]),true);
  assert.equal(bbdownAvailable([{name:'bbdown',installed:true,enabled:false,available:true}]),false);
  assert.deepEqual(filesJobRequest(url,'Movies','best',false,{
    kind:'playlist',bbdownEngine:'bbdown',selectedIndices:[2,1],
  }),{url,engine:'bbdown',content_type:'video',folder:'Movies',overrides:{quality:'best',pages:'1,2'}});
  assert.throws(()=>filesJobRequest('https://bilibili.com.evil.example/video/BV1UT4y1Q7GV/',null,'best',false,
    {kind:'playlist',bbdownEngine:'bbdown',selectedIndices:[1]}));
  assert.throws(()=>filesJobRequest(url,null,'best',false,{kind:'playlist',bbdownEngine:'bbdown',selectedIndices:[10000]}));
  assert.throws(()=>filesJobRequest(url,null,'1080',false,{kind:'playlist',bbdownEngine:'bbdown',selectedIndices:[1]}));
  assert.throws(()=>filesJobRequest(url,null,'best',false,{kind:'playlist',bbdownEngine:'bbdown',selectedIndices:[1],submissionId:'bad'}));
  assert.throws(()=>filesJobRequest(url,null,'best',false,{kind:'playlist',bbdownEngine:'bbdown',selectedIndices:[1],manifestEngine:'n-m3u8dl-re'}));
});

test('nine content types are never inferred from fabricated metadata',()=>{
  const video={kind:'video',formats:[{vcodec:'avc1',acodec:'mp4a'}]};
  const music={kind:'video',formats:[{vcodec:'none',acodec:'opus'}]};
  const many={kind:'playlist',entries:[{index:1,title:'Track'}]};
  assert.equal(classifyPreview('https://example.org/watch',video),'video');
  assert.equal(classifyPreview('https://example.org/music',music),'audio');
  assert.equal(classifyPreview('https://example.org/playlist/abc',many),'playlist');
  assert.equal(classifyPreview('https://example.org/channel/videos',many),'channel');
  assert.equal(classifyPreview('https://example.org/albums/summer',many),'gallery');
  assert.equal(classifyPreview('https://example.org/manga/chapter/1',many),'manga');
  assert.equal(classifyPreview('https://example.org/file.zip',{kind:'direct'}),'direct');
  assert.equal(classifyPreview('magnet:?xt=urn:btih:abc',null),'torrent');
  assert.equal(classifyPreview('https://example.org/index.html',null),'unsupported');
  assert.equal(looksLikeDirectFile('https://example.org/book.pdf'),true);
  assert.equal(looksLikeDirectFile('https://example.org/index.html'),false);
});

test('selection works within filtered entries without touching the other checked items',()=>{
  const first=new Set([1,2,3,4]);
  const selected=chooseFiltered(first,[{index:2},{index:4}],false);
  assert.deepEqual([...selected].sort(),[1,3]);
  assert.deepEqual([...chooseFiltered(selected,[{index:4}],true)].sort(),[1,3,4]);
  assert.deepEqual(previewRows({entries:[{index:2,title:'Older',timestamp:1},
    {index:1,title:'Newer',timestamp:2}]}).map(item=>item.index),[2,1]);
  assert.match(dialog,/IntersectionObserver/);
  assert.match(dialog,/root:containerNode/);
  assert.match(dialog,/grid-item/);
});

test('unsupported direct fallback and torrent metadata limitations are explicit',()=>{
  assert.doesNotMatch(dialog,/We could not find a supported download at this link/);
  assert.match(dialog,/Try as a direct file/);
  assert.match(dialog,/Invalid torrent link/);
  assert.match(dialog,/api\('\/torrent-manifest','POST'/);
  assert.match(dialog,/Packing these pages into one comic book file is not available yet/);
  assert.match(dialog,/Tree view/);
  assert.match(dialog,/Flat list/);
  assert.match(dialog,/sortOption\('type','name',t\('downloader_bridge', 'Name'\)\)/);
});

test('detected dialog categories are server-routed; a Files context still carries its folder',()=>{
  const options=[
    ['video',false,'video'],['audio',true,'audio'],['playlist',false,'video'],
    ['playlist',true,'audio'],['channel',false,'video'],['gallery',false,'images'],
    ['manga',false,'manga'],['direct',false,'direct'],
  ];
  for(const [kind,audio,expected] of options){
    const opts={kind,selectedIndices:[1],cbz:false};
    const request=filesJobRequest('https://example.org/item',null,'best',audio,opts);
    assert.equal(request.content_type,expected,kind);
    assert.equal('folder' in request,false,'implicit destinations are resolved by signed gateway');
  }
  const folder=filesJobRequest('https://example.org/file.zip','Projects/2026','best',false,{kind:'direct'});
  assert.equal(folder.content_type,'direct');
  assert.equal(folder.folder,'Projects/2026');
});

test('skip outcome produces native toast and never claims delivered Files verification',()=>{
  assert.match(source,/file\.skipped===true/);
  assert.match(source,/downloadStatusDetail\(\{\.\.\.job,status:'skipped'\}\)/);
  assert.match(SKIPPED_DETAIL,/Download skipped: a file already exists in Nextcloud Files/);
  assert.match(SKIPPED_DETAIL,/The existing file was kept/);
});

test('dialog passes created job ID to header and supports a skip toast even for fast jobs',()=>{
  const bridgeSource=source;
  assert.match(dialog,/const created=await api\('\/jobs','POST',body\)/);
  assert.match(dialog,/queued\(created\);dialog.close\(\)/);
  assert.match(bridgeSource,/new CustomEvent\('downloader:job-queued'/);
  assert.match(bridgeSource,/const justQueued = new Set<string>\(\)/);
  assert.match(bridgeSource,/justQueued.has\(job.id\)/);
  assert.match(bridgeSource,/downloadStatusDetail\(\{\.\.\.job,status:'skipped'\}\)/);
  assert.match(SKIPPED_DETAIL,/Download skipped: a file already exists/);
  assert.match(bridgeSource,/justQueued.delete\(job.id\)/);
});

test('split-format videos are video; real audio-only is audio; missing codecs are unknown',()=>{
  const split={kind:'video',formats:[
    ...Array.from({length:37},(_,i)=>({format_id:'v'+i,vcodec:'avc1.640028',acodec:'none'})),
    ...Array.from({length:10},(_,i)=>({format_id:'a'+i,vcodec:'none',acodec:'opus'})),
    ...Array.from({length:6},(_,i)=>({format_id:'unknown'+i})),
  ]};
  assert.equal(classifyPreview('https://www.youtube.com/watch?v=aqz-KE-bpKQ',split),'video');
  assert.equal(classifyPreview('https://example.org/song',{kind:'video',
    formats:[{vcodec:'none',acodec:'opus'},{acodec:'mp4a'},{format_id:'unknown'}]}),'audio');
  assert.equal(classifyPreview('https://example.org/unknown',{kind:'video',
    formats:[{format_id:'unknown'},{vcodec:'none',acodec:'none'}]}),'direct');
});

test('empty generic video preview and file-shaped link use direct-file state',()=>{
  assert.equal(classifyPreview('https://example.org/watch',{kind:'video',formats:[]}), 'direct');
  assert.equal(classifyPreview('https://proof.ovh.net/files/10Mb.dat',{kind:'video',
    formats:[{vcodec:'avc1',acodec:'none'}]}), 'direct');
  assert.equal(looksLikeDirectFile('https://proof.ovh.net/files/10Mb.dat'),true);
});

test('dialog hides technical errors and does not expose internal engines',()=>{
  assert.doesNotMatch(dialog,/Detected by Core extractor|Size unavailable from extractor|Core API does not expose|yt-dlp metadata inspection failed/);
  assert.doesNotMatch(dialog,/message\(error instanceof Error\?error.message/);
  assert.doesNotMatch(dialog,/render\('unsupported',null,reason\)/);
});

test('Core thumbnail, duration, dates and Live metadata survive without invented fields',()=>{
  const rows=previewRows({entries:[
    {index:1,title:'Missing',thumbnail:null,duration:null,timestamp:null,upload_date:null,is_live:null},
    {index:2,title:'Live event',thumbnail:'https://cdn.example/real.jpg',duration:81,
      timestamp:1730000000,upload_date:'20241027',is_live:true},
    {index:3,title:'HTTP image',thumbnail:'http://cdn.example/cover.png',timestamp:1700000000},
    {index:4,title:'Unsafe image',thumbnail:'javascript:alert(1)',duration:0},
    {index:5,title:'Invalid upload date with timestamp fallback',upload_date:'20240230',timestamp:1730000000},
  ]});
  assert.equal(rows[0].thumbnail,null);
  assert.equal(rows[0].duration,null);
  assert.equal(rows[0].timestamp,null);
  assert.equal(rows[0].is_live,null);
  assert.equal(previewMeta(rows[0]),'');
  assert.equal(rows[1].thumbnail,'https://cdn.example/real.jpg');
  const originalOC=globalThis.OC;
  try {
    globalThis.OC={getLocale:()=> 'en-US'};
    assert.equal(localizedPreviewDate('20241027'),'Oct 27, 2024');
    assert.equal(localizedPreviewDate(1730000000),'Oct 27, 2024');
    assert.equal(previewMeta(rows[1]),'Oct 27, 2024 · 1:21');
    globalThis.OC={getLocale:()=> 'de-DE'};
    assert.equal(localizedPreviewDate('20241027'),'27.10.2024');
    globalThis.OC={getLocale:()=> 'he-IL'};
    assert.equal(localizedPreviewDate('20241027'),'27 באוק׳ 2024');
    assert.equal(localizedPreviewDate('20240230'),'');
    assert.equal(localizedPreviewDate('not-a-date'),'');
  } finally {
    if(originalOC===undefined)delete globalThis.OC;else globalThis.OC=originalOC;
  }
  assert.equal(rows[1].is_live,true);
  assert.equal(rows[2].thumbnail,'http://cdn.example/cover.png');
  assert.equal(previewMeta(rows[2]),'Nov 14, 2023');
  assert.equal(rows[3].thumbnail,null);
  assert.equal(previewMeta(rows[4]),'Oct 27, 2024');
  assert.deepEqual(rows.map(r=>r.index),[1,2,3,4,5]);
  assert.match(dialog,/row\.is_live/);
  assert.match(dialog,/dl-entry-live-badge/);
  assert.match(dialog,/preview\?\.is_live===true/);
  assert.match(dialog,/Thumbnail unavailable/);
  assert.match(dialog,/previewMeta\(row\)/);
});

test('Core next_offset pages beyond 100 with no client-side timestamp sorting',()=>{
  const initial={offset:0,has_more:true,next_offset:100,entries:
    Array.from({length:100},(_,i)=>({index:i+1,title:String(i),timestamp:100-i}))};
  const later={offset:100,has_more:true,next_offset:124,entries:
    Array.from({length:24},(_,i)=>({index:i+101,title:'Later '+i,timestamp:i+10000}))};
  const done={offset:124,has_more:false,next_offset:null,entries:[
    {index:125,title:'Final',timestamp:1}]};
  const first=appendPreviewPage([],initial,0);
  assert.equal(first.rows.length,100);assert.equal(first.nextOffset,100);
  const second=appendPreviewPage(first.rows,later,100);
  assert.equal(second.rows.length,124);assert.equal(second.nextOffset,124);
  assert.deepEqual(second.rows.slice(99,102).map(r=>r.index),[100,101,102]);
  const complete=appendPreviewPage(second.rows,done,124);
  assert.equal(complete.rows.length,125);assert.equal(complete.nextOffset,null);
  const repeated=appendPreviewPage(complete.rows,later,100);
  assert.equal(repeated.rows.length,125,'duplicates must not accumulate');
  assert.match(dialog,/max_entries:PAGE,offset:next/);
  assert.match(dialog,/result.offset!==next/);
  assert.match(dialog,/previewNextOffset!==null/);
});

test('Torrent tree, flat view, size/name sort and filter-scoped uncheck keep other selections',()=>{
  const files=torrentRows({file_count:3,files:[
    {index:1,path:'Album/a.mp3',name:'a.mp3',size_bytes:20},
    {index:2,path:'Album/Sub/b.mp3',name:'b.mp3',size_bytes:300},
    {index:3,path:'Cover.jpg',name:'Cover.jpg',size_bytes:10},
  ]});
  assert.equal(files.length,3);

  // The inline query matches the file's name only; neither folder is a filename.
  assert.deepEqual(torrentMatches(files,'Album').map(f=>f.index),[]);
  assert.deepEqual(torrentMatches(files,'Sub').map(f=>f.index),[]);
  assert.deepEqual(torrentMatches(files,'MP3').map(f=>f.index),[1,2]);
  assert.deepEqual(torrentMatches(files,'a.mp3').map(f=>f.index),[1]);

  // The funnel's separate path criterion searches partial directory segments.
  assert.deepEqual(torrentMatches(files,'','name',{path:'alb'}).map(f=>f.index),[1,2]);
  assert.deepEqual(torrentMatches(files,'','name',{path:'suB'}).map(f=>f.index),[2]);
  assert.deepEqual(torrentMatches(files,'','name',{path:'cover'}).map(f=>f.index),[]);

  // The implementation currently includes the leading dot in lowercased extension keys.
  assert.deepEqual(torrentMatches(files,'','name',{extensions:new Set(['.mp3'])}).map(f=>f.index),[1,2]);
  assert.deepEqual(torrentMatches(files,'','name',{extensions:new Set(['.jpg'])}).map(f=>f.index),[3]);
  assert.deepEqual(torrentMatches(files,'','name',{extensions:new Set(['.mp3','.jpg'])}).map(f=>f.index),[1,2,3]);
  // Extension option labels display mp3, while the criteria above retain .mp3.
  assert.match(dialog,/label\.append\(check,e\('span',ext\?ext\.slice\(1\):t\('downloader_bridge', 'No extension'\)\)\)/);

  assert.deepEqual(torrentMatches(files,'','name',{minBytes:20,maxBytes:300}).map(f=>f.index),[1,2]);
  assert.deepEqual(torrentMatches(files,'','name',{minBytes:21,maxBytes:300}).map(f=>f.index),[2]);
  assert.deepEqual(torrentMatches(files,'','name',{maxBytes:10}).map(f=>f.index),[3]);

  // All four filters combine by AND. A mismatch in any one returns no files.
  const combined={path:'Sub',extensions:new Set(['.mp3']),minBytes:21,maxBytes:350};
  assert.deepEqual(torrentMatches(files,'b','name',combined).map(f=>f.index),[2]);
  assert.deepEqual(torrentMatches(files,'a','name',combined).map(f=>f.index),[]);
  assert.deepEqual(torrentMatches(files,'b','name',{...combined,maxBytes:299}).map(f=>f.index),[]);
  assert.deepEqual(torrentMatches(files,'b','name',{...combined,extensions:new Set(['.jpg'])}).map(f=>f.index),[]);
  assert.deepEqual(torrentMatches(files,'b','name',{...combined,path:'Other'}).map(f=>f.index),[]);

  assert.deepEqual(torrentMatches(files,'','size').map(f=>f.index),[3,1,2]);
  const tree=torrentTree(files);
  assert.equal(tree.folders.get('Album').files[0].name,'a.mp3');
  assert.equal(tree.folders.get('Album').folders.get('Sub').files[0].index,2);

  let selected=new Set(files.map(f=>f.index));
  const scoped=torrentMatches(files,'','name',combined);
  selected=chooseFiltered(selected,scoped,false);
  assert.deepEqual([...selected].sort(),[1,3]);
  selected=chooseFiltered(selected,scoped,true);
  assert.deepEqual([...selected].sort(),[1,2,3]);

  // A filtered-out unchecked item cannot make the visible folder/root indeterminate.
  selected=chooseFiltered(selected,[files[1]],false);
  const visible=torrentMatches(files,'a.mp3');
  assert.equal(visible.length,1);
  assert.equal(visible.every(file=>selected.has(file.index)),true);
  assert.equal(files.every(file=>selected.has(file.index)),false);

  assert.match(dialog,/drawTree\(torrentTree\(matches\),fullTree,children\)/);
  assert.match(dialog,/else for\(const file of matches\)children.append\(fileLabel\(file,true\)\)/);
  assert.match(dialog,/folderRow\(t\('downloader_bridge', 'All files'\),matches,manifestFiles\)/);
  assert.match(dialog,/selected=chooseFiltered\(selected,rows,checked\)/);
  assert.match(dialog,/const matching=\(\)=>torrentMatches\(manifestFiles,query\.value,order,\{/);
  assert.match(dialog,/extensions,minBytes,maxBytes,path:pathQuery\.value/);
  assert.match(dialog,/const checked=rows\.filter\(row=>selected\.has\(row\.index\)\)\.length/);
  assert.match(dialog,/check\.indeterminate=checked>0 && checked<rows\.length/);
  assert.match(dialog,/check\.addEventListener\('change',\(\)=>applyScope\(scopeRows,check\.checked\)\)/);
  assert.match(dialog,/query\.placeholder=t\('downloader_bridge', 'File name'\)/);
  assert.match(dialog,/pathQuery\.placeholder=t\('downloader_bridge', 'Path segment'\)/);
  assert.match(dialog,/const typeGroup=e\('fieldset','','dl-torrent-type-filter'\)/);
  assert.match(dialog,/const sizeGroup=e\('fieldset','','dl-torrent-size-filter'\)/);
  assert.match(dialog,/const pathGroup=e\('fieldset','','dl-torrent-path-filter'\)/);
  assert.doesNotMatch(dialog,/torrent_base64:btoa\(binary\)/);
  assert.doesNotMatch(dialog,/seed-time|seed-ratio|Seeding controls/i);
});

test('round 4: dynamic extensions begin checked; explicitly empty checked set hides every file',()=>{
  const files=torrentRows({files:[
    {index:1,path:'A/song.mp3',name:'song.mp3',size_bytes:11},
    {index:2,path:'A/photo.jpg',name:'photo.jpg',size_bytes:12},
    {index:3,path:'README',name:'README',size_bytes:13},
  ]});
  assert.deepEqual(torrentMatches(files,'','name',{extensions:new Set()}),[]);
  assert.deepEqual(torrentMatches(files,'','name',{extensions:new Set(['.mp3','.jpg',''])}).length,3);
  assert.equal(torrentMatches(files).length,3,'omitted criterion remains unrestricted');
  const picker=dialog.split('function torrentPicker() {')[1]?.split('function showTorrentManifest(')[0];
  assert.match(picker,/availableExtensions=\[\.\.\.new Set\(manifestFiles\.map\(torrentExtension\)\)\]/);
  assert.match(picker,/const extensions=new Set\(availableExtensions\)/);
  assert.match(picker,/check\.type='checkbox';check\.checked=true/);
  assert.match(dialog,/!\(extensions instanceof Set\) \|\| extensions\.has\(torrentExtension\(item\)\)/);
  assert.match(picker,/ext\?ext\.slice\(1\):t\('downloader_bridge', 'No extension'\)/);
});

test('round 4: selected folder weights count hidden files while tri-state stays visible-only',()=>{
  const files=torrentRows({files:[
    {index:1,path:'Album/a.mp3',name:'a.mp3',size_bytes:10},
    {index:2,path:'Album/Sub/b.mp3',name:'b.mp3',size_bytes:90},
    {index:3,path:'Other/c.txt',name:'c.txt',size_bytes:400},
  ]});
  const full=torrentTree(files);
  const album=full.folders.get('Album');
  const selected=new Set([1,2]);
  const visible=torrentMatches(files,'a.mp3');
  assert.deepEqual(visible.map(f=>f.index),[1]);
  assert.equal(torrentSelectedBytes(visible,selected),10);
  assert.equal(torrentSelectedBytes(files,selected),100);
  const descendants=node=>[...node.files,...[...node.folders.values()].flatMap(descendants)];
  assert.equal(torrentSelectedBytes(descendants(album),selected),100);
  selected.delete(1);
  assert.equal(torrentSelectedBytes(descendants(album),selected),90,
    'selected hidden descendant must continue contributing to the folder label');
  assert.match(dialog,/const allRows=descendants\(fullNode\.folders\.get\(name\)\)/);
  assert.match(dialog,/sizeOutput\.textContent=sizeLabel\(torrentSelectedBytes\(totalRows,selected\)\)/);
  assert.match(dialog,/const checked=rows\.filter\(row=>selected\.has\(row\.index\)\)\.length/);
});

test('round 4: All files is a real tree root with all-manifest click scope',()=>{
  const files=torrentRows({files:[
    {index:1,path:'One/a.mp3',name:'a.mp3',size_bytes:1},
    {index:2,path:'Two/b.jpg',name:'b.jpg',size_bytes:2},
  ]});
  const visible=torrentMatches(files,'a.mp3');
  assert.equal(visible.length,1);
  assert.deepEqual([...chooseFiltered(new Set([1,2]),files,false)],[],
    'root unchecks hidden files too, unlike a visible-only folder');
  const picker=dialog.split('function torrentPicker() {')[1]?.split('function showTorrentManifest(')[0];
  assert.match(picker,/folderRow\(t\('downloader_bridge', 'All files'\),matches,manifestFiles,manifestFiles\)/);
  assert.match(picker,/group\.classList\.add\('dl-torrent-all-files'\)/);
  assert.match(picker,/files\.append\(group\)/);
  assert.match(picker,/const group=e\('details','','dl-torrent-folder'\)/);
  assert.match(picker,/heading\.append\(expander,folderCheck/);
  assert.match(picker,/check\.addEventListener\('change',\(\)=>applyScope\(scopeRows,check\.checked\)\)/);
  assert.match(picker,/check\.checked=rows\.length>0 && checked===rows\.length/);
  assert.match(source,/\.dl-torrent-children\{/);
});

test('round 4: desktop order menu offers both type and direction with leading checks',()=>{
  const files=torrentRows({files:[
    {index:1,path:'c.txt',name:'c.txt',size_bytes:5},
    {index:2,path:'a.txt',name:'a.txt',size_bytes:50},
    {index:3,path:'b.txt',name:'b.txt',size_bytes:15},
  ]});
  assert.deepEqual(torrentMatches(files).map(f=>f.index),[2,3,1],
    'default is by filename ascending A–Z');
  assert.deepEqual(torrentMatches(files,'','name',{},'desc').map(f=>f.index),[1,3,2]);
  assert.deepEqual(torrentMatches(files,'','size',{},'asc').map(f=>f.index),[1,3,2]);
  assert.deepEqual(torrentMatches(files,'','size',{},'desc').map(f=>f.index),[2,3,1]);
  const picker=dialog.split('function torrentPicker() {')[1]?.split('function showTorrentManifest(')[0];
  assert.match(picker,/let view='tree', order='name', direction='asc'/);
  assert.match(picker,/sortOption\('type','name',t\('downloader_bridge', 'Name'\)\)/);
  assert.match(picker,/sortOption\('type','size',t\('downloader_bridge', 'Size'\)\)/);
  assert.match(picker,/sortOption\('direction','asc',t\('downloader_bridge', 'Ascending \(A–Z\)'\)\)/);
  assert.match(picker,/sortOption\('direction','desc',t\('downloader_bridge', 'Descending \(Z–A\)'\)\)/);
  assert.match(picker,/sortMenu\.append\([\s\S]*divider,[\s\S]*sortOption\('direction'/);
  assert.match(picker,/divider\.setAttribute\('role','separator'\)/);
  assert.match(picker,/const tick=e\('span','✓','dl-torrent-sort-check'\)/);
  assert.match(picker,/button\.append\(tick,e\('span',label\)\)/);
  assert.match(picker,/button\.setAttribute\('aria-checked',String\(checked\)\)/);
  assert.match(picker,/tick\.hidden=!checked/);
  assert.match(source,/\.dl-torrent-sort-divider\{[\s\S]*border-top:2px/);
});

test('round 4: filter button is absent and filters precede view/order and the tree',()=>{
  const picker=dialog.split('function torrentPicker() {')[1]?.split('function showTorrentManifest(')[0];
  assert.doesNotMatch(picker,/filterButton|filterPanel\.hidden|Filter torrent files/);
  assert.match(picker,/filterPanel\.append\(typeGroup,sizeGroup,nameGroup,pathGroup\)/);
  assert.match(picker,/nameGroup\.append\(e\('legend',t\('downloader_bridge', 'File name'\)\)\)/);
  assert.match(picker,/query\.setAttribute\('aria-label',t\('downloader_bridge', 'Filter by file name'\)\)/);
  assert.match(picker,/controls\.append\(viewControl,sortControl\)/);
  assert.match(picker,/picker\.append\(filterPanel,controls,selectionLine,files\)/);
  assert.match(picker,/sortMenu\.hidden=true/);
  assert.match(source,/\.dl-torrent-filter-panel\{display:grid/);
  assert.doesNotMatch(source,/\.dl-torrent-filter-panel\[hidden\]/);
  assert.match(source,/\.dl-link-dialog \.dl-segmented-toggle \.dl-segmented-button\{/);
  assert.match(source,/mask:var\(--header-menu-icon-mask\)/);
  assert.doesNotMatch(source,/stroke-linejoin:round;opacity:\.76/);
});

test('torrent picker is immediately visible without Inspect/upload, and failures have no action',()=>{
  const picker=dialog.split('function torrentPicker() {')[1]?.split('function showTorrentManifest(')[0];
  assert.ok(picker,'torrentPicker source must exist');
  assert.match(picker,/const picker=e\('div','','dl-picker dl-torrent-picker'\)/);
  assert.match(picker,/picker\.append\(filterPanel,controls,selectionLine,files\)/);
  assert.doesNotMatch(picker,/e\('details','','dl-options|summary',t\('downloader_bridge', 'Advanced'\)|inspectUploadedTorrent/);
  assert.doesNotMatch(dialog,/dl-torrent-native-file|dl-torrent-upload-row|Choose \.torrent file|inspectUploadedTorrent|torrent_base64/);
  assert.match(dialog,/else details\.append\(torrentPicker\(\)\)/);
  assert.match(dialog,/if\(!manifestFiles\.length\)details\.append\(e\('p',t\('downloader_bridge', 'No selectable files were reported/);
  assert.match(dialog,/details\.replaceChildren\(\);\s*message\(remoteTorrentSource\(currentUrl\)\?/);
  assert.doesNotMatch(dialog,/details\.replaceChildren\(torrentPicker\(\)\)/);
  assert.match(dialog,/download\.hidden=kind==='unsupported' \|\| \(kind==='torrent' && torrentSource==='none'\)/);
  assert.match(dialog,/if\(!\/\^magnet:/);
});

test('channel search and selection filters are nested in the single Advanced fieldset',()=>{
  assert.match(dialog,/const advanced=e\('details','','dl-options'\)/);
  assert.match(dialog,/advanced\.append\(e\('summary',t\('downloader_bridge', 'Advanced'\)\)\)/);
  assert.match(dialog,/function itemPicker\(type, advanced\)/);
  assert.match(dialog,/const filters=e\('fieldset','','dl-advanced-filters'\)/);
  assert.match(dialog,/filters\.append\(e\('legend',t\('downloader_bridge', 'Search \/ filter'\)\)\)/);
  assert.match(dialog,/filters\.append\(labeled\(t\('downloader_bridge', 'Filter loaded items'\),filter\)\)/);
  assert.match(dialog,/filters\.append\(labeled\(t\('downloader_bridge', 'Maximum visible items'\),count\)\)/);
  assert.match(dialog,/advanced\.append\(filters\)/);
  assert.match(dialog,/details\.append\(itemPicker\(kind,advanced\)\)/);
  assert.match(source,/\.dl-advanced-filters\{display:grid;gap:10px/);
  assert.match(source,/border:1px solid var\(--color-border,#ddd\)/);
  assert.doesNotMatch(dialog,/e\('summary','Advanced filters'\)/);
});

test('Torrent submission selects actual one-based aria2 file indices and requires verified remote metadata',()=>{
  const magnet='magnet:?xt=urn:btih:0123456789012345678901234567890123456789';
  const payload=filesJobRequest(magnet,null,'best',false,{kind:'torrent',selectedIndices:[3,1,2]});
  assert.equal(payload.engine,'aria2c');
  assert.equal(payload.content_type,'torrent');
  assert.deepEqual(payload.overrides,{options:{'select-file':'1,2,3'}});
  assert.throws(()=>filesJobRequest('https://example.org/data.torrent',null,'best',false,
    {kind:'torrent',selectedIndices:[1]}),/magnet link/);
  assert.throws(()=>filesJobRequest(magnet,null,'best',false,
    {kind:'torrent',selectedIndices:[]}),/Select at least/);
  const remote=filesJobRequest('https://example.org/data.torrent',null,'best',false,
    {kind:'torrent',selectedIndices:[1,3],torrentMetadataSha256:'a'.repeat(64)});
  assert.deepEqual(remote.overrides,{options:{'select-file':'1,3'},torrent_metadata_sha256:'a'.repeat(64)});
});

test('advanced subtitle checkbox and label share the Audio only row alignment',()=>{
  assert.match(dialog,/const subToggle=e\('label','','dl-audio-toggle dl-subtitle-toggle'\)/);
  assert.match(dialog,/subToggle\.append\(subtitles,e\('span',t\('downloader_bridge', 'Download subtitles'\)\)\)/);
  assert.match(dialog,/subFrame\.append\(subToggle\)/);
  assert.doesNotMatch(dialog,/labeled\(t\('downloader_bridge', 'Download subtitles'\),subtitles\)/);
  assert.match(source,/\.dl-options \.dl-audio-toggle\{display:flex;align-items:center;gap:6px\}/);
  assert.match(source,/\.dl-options \.dl-subtitle-toggle input\{width:18px;height:18px;margin:0\}/);
});


test('advanced subtitles use an offset legend frame around both controls',()=>{
  const advanced=dialog.split('function advancedVideo(')[1].split('function drawRows(')[0];
  assert.match(advanced,/const subFrame=e\('fieldset','','dl-subtitles-frame'\)/);
  assert.match(advanced,/subFrame\.append\(e\('legend',t\('downloader_bridge', 'Subtitles'\)\)\)/);
  assert.match(advanced,/subFrame\.append\(subToggle\)/);
  assert.match(advanced,/subFrame\.append\(labeled\(t\('downloader_bridge', 'Subtitle language'\),subtitleLanguage\)\)/);
  assert.match(source,/\.dl-link-dialog \.dl-subtitles-frame\{display:grid;gap:8px;box-sizing:border-box;/);
  assert.match(source,/width:max-content;max-width:100%;min-width:0;margin:0;padding:8px 10px 10px;/);
  assert.match(source,/border:1px solid color-mix\(in srgb,var\(--color-border,#ddd\) 65%,transparent\)/);
  assert.match(source,/\.dl-link-dialog \.dl-subtitles-frame legend\{margin-inline-start:25%/);
});

test('Format sits after the subtitles frame in a top-aligned wrapping row',()=>{
  const advanced=dialog.split('function advancedVideo(')[1].split('function drawRows(')[0];
  assert.match(advanced,/const optionsRow=e\('div','','dl-advanced-media-row'\)/);
  assert.ok(advanced.indexOf('optionsRow.append(subFrame)') <
    advanced.indexOf("optionsRow.append(labeled(t('downloader_bridge', 'Format'),container))"));
  assert.match(advanced,/optionsRow\.append\(labeled\(t\('downloader_bridge', 'Format'\),container\)\)/);
  assert.match(advanced,/advanced\.append\(optionsRow\)/);
  assert.doesNotMatch(dialog,/labeled\('Container',container\)/);
  assert.match(source,/\.dl-link-dialog \.dl-advanced-media-row\{display:flex;align-items:flex-start;gap:14px;/);
  assert.match(source,/width:max-content;max-width:100%;flex-wrap:wrap/);
});

test('no detected subtitle languages keeps the selector disabled and explains why',()=>{
  assert.equal(shouldDisableSubtitleLanguage(false,false,[].length>0),true);
  assert.equal(shouldDisableSubtitleLanguage(true,false,[].length>0),true);
  assert.match(dialog,/subtitleLanguagesAvailable=subtitleLanguages\.length>0/);
  assert.match(dialog,/subtitleLanguage\.disabled=true/);
  assert.match(dialog,/if\(!subtitleLanguagesAvailable\)\s+subFrame\.append\(e\('small',t\('downloader_bridge', 'No subtitles available\.'\),'dl-subtitles-unavailable'\)\)/);
  assert.match(source,/\.dl-link-dialog \.dl-subtitles-frame \.dl-input:disabled\{opacity:\.55;/);
  assert.match(source,/background:var\(--color-background-dark,#f4f4f4\);cursor:not-allowed/);
});

test('available subtitle languages enable only when checked and not Audio only',()=>{
  assert.equal(shouldDisableSubtitleLanguage(false,false,['en'].length>0),true);
  assert.equal(shouldDisableSubtitleLanguage(true,false,['en'].length>0),false);
  assert.equal(shouldDisableSubtitleLanguage(true,true,['en'].length>0),true);
  assert.match(dialog,/subtitles\.addEventListener\('change',\(\)=>\{\s+subtitleLanguage\.disabled=shouldDisableSubtitleLanguage\(\s+subtitles\.checked,Boolean\(audioOnly\?\.checked\),subtitleLanguagesAvailable\)/);
  assert.match(dialog,/subtitles\.disabled=audioOnly\.checked;\s+subtitleLanguage\.disabled=shouldDisableSubtitleLanguage\(\s+subtitles\.checked,audioOnly\.checked,subtitleLanguagesAvailable\)/);
});

test('direct-file details remain in the box while a verified file has no status message',()=>{
  assert.match(dialog,/form\.append\(line,status,connectionHelp,details,buttons\)/);
  assert.match(dialog,/details\.append\(e\('h3',t\('downloader_bridge', 'Direct file'\)\)\);/);
  assert.match(dialog,/details\.append\(e\('p',t\('downloader_bridge', 'Name: \{filename\}', \{filename\}\)\)/);
  assert.match(dialog,/e\('p',t\('downloader_bridge', 'Type: \{fileType\}', \{fileType\}\)\),e\('p',t\('downloader_bridge', 'Size: \{size\}', \{size:sizeLabel\(bytes\)\}\)\)/);
  assert.match(dialog,/We have not confirmed this file\\'s type or size/);
  assert.doesNotMatch(dialog,/File details are shown above|File details are shown below/);
});


test('dialog has no visible title and hides status text unless a problem exists',()=>{
  assert.doesNotMatch(dialog,/Download into my Files|dl-dialog-heading|aria-labelledby/);
  assert.match(dialog,/dialog\.setAttribute\('aria-label',t\('downloader_bridge', 'Download link'\)\)/);
  assert.match(dialog,/form\.append\(line,status,connectionHelp,details,buttons\)/);
  assert.match(dialog,/status\.hidden=true/);
  assert.match(dialog,/const message=\(text\)=>\{status\.textContent=text;status\.hidden=!text;\}/);
  assert.doesNotMatch(dialog,/Link checked\. Review your choices|Detecting content type…|Choose items to download|Loading more items…/);
  assert.match(dialog,/spinner\.hidden=false/);
  assert.match(dialog,/message\(linkFailureMessage\(failure\)\)/);
  assert.match(dialog,/message\(t\('downloader_bridge', 'Invalid torrent link\.'\)\)/);
  assert.match(dialog,/Could not load the torrent file list\. Check the magnet link\./);
  assert.match(dialog,/message\(t\('downloader_bridge', 'Could not load more items\. Please try again\.'\)\)/);
  assert.match(dialog,/message\(value\?linkFailureMessage\(classifyLinkFailure\(value\)\):''\)/);
});


test('quality picker is inline and accessible without a visible label; other inputs keep content width',()=>{
  assert.match(dialog,/qualityPicker\.setAttribute\('aria-label',t\('downloader_bridge', 'Quality'\)\)/);
  assert.match(dialog,/media\.append\(qualityPicker\)/);
  assert.doesNotMatch(dialog,/const qualityLabel=labeled\(t\('downloader_bridge', 'Quality'\),qualityPicker\)/);
  assert.doesNotMatch(dialog,/qualityLabel\.classList\.add\('dl-quality-label'\)/);
  assert.match(source,/\.dl-media-row select\.dl-input\{flex:0 1 auto;width:max-content;max-width:100%\}/);
  assert.match(source,/\.dl-link-dialog select\.dl-input\{width:max-content;field-sizing:content;max-width:100%;/);
  assert.match(source,/\.dl-link-dialog \.dl-label\{width:max-content;max-width:100%;justify-self:start\}/);
  assert.match(source,/\.dl-link-dialog \.dl-options\{width:max-content;max-width:100%;justify-self:start\}/);
  assert.match(source,/\.dl-link-dialog \.dl-options\[open\]\{justify-items:start\}/);
  assert.match(source,/\.dl-link-dialog \.dl-options input:not\(\[type=checkbox\]\)\{width:max-content;/);
  assert.match(source,/\.dl-link-dialog \.dl-picker-controls\{width:max-content;max-width:100%\}/);
  assert.match(source,/\.dl-link-dialog \.dl-detected\{justify-items:start\}/);
  assert.match(source,/\.dl-link-dialog \.dl-picker\{width:100%;max-width:100%;min-width:0;justify-self:stretch\}/);
  assert.match(source,/\.dl-link-line input\{flex:1;min-width:0\}/);
  assert.match(source,/\.dl-playlist-list\{display:grid/);
  assert.match(source,/\.dl-gallery-grid\{display:grid/);
  assert.match(dialog,/subFrame\.append\(labeled\(t\('downloader_bridge', 'Subtitle language'\),subtitleLanguage\)\)/);
  assert.match(dialog,/optionsRow\.append\(labeled\(t\('downloader_bridge', 'Format'\),container\)\)/);
});


test('video, audio and live recording default to the same plain Best quality label',()=>{
  assert.equal((dialog.match(/\['best',t\('downloader_bridge', 'Best quality'\)\]/g)||[]).length,3);
  assert.doesNotMatch(dialog,/Best available video|Best available audio/);
});


test('direct-file detection uses a signed HEAD probe and never invents file metadata',()=>{
  assert.match(dialog,/if\(looksLikeDirectFile\(value\)\)\{/);
  assert.match(dialog,/metadata=await api\('\/direct-metadata','POST',\{url:inspectedUrl\}\)/);
  assert.match(dialog,/Number\.isSafeInteger\(metadata\?\.size\)/);
  assert.match(dialog,/typeof metadata\?\.mime==='string'/);
  assert.match(dialog,/token!==generation\|\|closed\|\|currentUrl!==inspectedUrl/);
  assert.match(dialog,/We have not confirmed this file\\'s type or size/);
  assert.match(dialog,/\['text\/html','application\/xhtml\+xml'\]\.includes\(metadata\?\.mime\)/);
  assert.match(dialog,/kind='unsupported'/);
  assert.doesNotMatch(dialog,/fetch\(inspectedUrl/);
});


test('gallery identity preview never mistakes an older Core response for selectable files',()=>{
  const fixture={extractor:'gallery-dl',kind:'playlist',offset:0,has_more:true,next_offset:2,entries:[
    {index:1,title:'A',selection_id:'a'.repeat(64)},{index:2,title:'B',selection_id:'b'.repeat(64)},
  ]};
  assert.equal(classifyPreview('https://example.org/album',fixture),'gallery');
  assert.equal(classifyPreview('https://example.org/album',{...fixture,entries:[{index:1,title:'Old'}]}),'unsupported');
  assert.equal(galleryPreviewIsSelectable(fixture),true);
  const first=appendPreviewPage([],fixture,0);
  const page={...fixture,offset:2,has_more:false,entries:[{index:3,title:'B moved',selection_id:'b'.repeat(64)},{index:4,title:'C',selection_id:'c'.repeat(64)}]};
  const second=appendPreviewPage(first.rows,page,2);
  assert.deepEqual(second.rows.map(row=>row.index),[1,2,4]);
  assert.deepEqual(selectedGalleryIdentities(second.rows,new Set([4,1])),['a'.repeat(64),'c'.repeat(64)]);
  assert.throws(()=>selectedGalleryIdentities(second.rows,new Set([99])));
  const request=filesJobRequest('https://example.org/album',null,'best',false,{kind:'gallery',extractor:'gallery-dl',galleryItemIds:['c'.repeat(64),'a'.repeat(64)]});
  assert.deepEqual(request,{url:'https://example.org/album',engine:'gallery-dl',content_type:'images',overrides:{gallery_item_ids:['a'.repeat(64),'c'.repeat(64)]}});
  assert.throws(()=>filesJobRequest('https://example.org/album',null,'best',false,{kind:'gallery',extractor:'gallery-dl',galleryItemIds:['a'.repeat(64),'a'.repeat(64)]}));
});

test('only a positive recording offer changes the video submission contract',()=>{
  const url='https://www.twitch.tv/fixture';
  const preview={kind:'video',recording_engine:'streamlink',is_live:true,live_status:'is_live'};
  assert.ok(recordingPreview(preview));
  assert.equal(classifyPreview(url,preview),'video');
  for(const bad of [{...preview,is_live:false},{...preview,live_status:'was_live'},
    {...preview,recording_engine:undefined},{...preview,kind:'playlist'}]) {
    assert.equal(recordingPreview(bad),false);
  }
  assert.deepEqual(filesJobRequest(url,null,'720',false,{kind:'video',recordingEngine:'streamlink'}),{
    url,engine:'streamlink',content_type:'video',overrides:{quality:'720p'},
  });
  assert.throws(()=>filesJobRequest(url,null,'best',true,{kind:'video',recordingEngine:'streamlink'}));
  assert.throws(()=>filesJobRequest(url,null,'best',false,{kind:'video',recordingEngine:'streamlink',container:'mp4'}));
  assert.throws(()=>filesJobRequest(url,null,'best',false,{kind:'video',recordingEngine:'streamlink',subtitles:true}));
  const job={engine:'streamlink',status:'downloading',can_stop:true};
  assert.ok(recordingCanStop(job));
  assert.equal(downloadStatus(job),'Recording');
  assert.equal(downloadBubbleStatus({...job,stop_requested:true}),'Finalizing recording…');
  assert.equal(recordingCanStop({...job,stop_requested:true}),false);
  assert.equal(recordingCanStop({...job,engine:'yt-dlp'}),false);
});

test('torrent name, path tie-breaks and size ties use Nextcloud regional collation without changing identities',()=>{
  const prior=globalThis.OC;
  const files=torrentRows({files:[
    {index:1,path:'Z/z.mp3',name:'z.mp3',size_bytes:20},
    {index:2,path:'Ä/ä.mp3',name:'ä.mp3',size_bytes:20},
    {index:3,path:'A/a.mp3',name:'a.mp3',size_bytes:20},
    {index:4,path:'Z/same.txt',name:'same.txt',size_bytes:10},
    {index:5,path:'Ä/same.txt',name:'same.txt',size_bytes:10},
  ]});
  const before=JSON.stringify(files);
  try{
    for(const [locale,letters,ties] of [
      ['de_DE',[3,2,1],[5,4]],['sv_SE',[3,1,2],[4,5]],
      ['not_a_locale_!',[3,2,1],[5,4]],['zz_ZZ',[3,2,1],[5,4]],
    ]){
      globalThis.OC={getLocale:()=>locale};
      assert.deepEqual(torrentMatches(files,'mp3').map(f=>f.index),letters);
      assert.deepEqual(torrentMatches(files,'mp3','name',{},'desc').map(f=>f.index),[...letters].reverse());
      assert.deepEqual(torrentMatches(files,'same').map(f=>f.index),ties);
      assert.deepEqual(torrentMatches(files,'','size').map(f=>f.index),[...ties,...letters]);
      assert.deepEqual(torrentMatches(files,'','size',{},'desc').map(f=>f.index),[...ties,...letters].reverse());
    }
    assert.equal(JSON.stringify(files),before);
    assert.equal(torrentSelectedBytes(files,new Set([2,4])),30);
  }finally{if(prior===undefined)delete globalThis.OC;else globalThis.OC=prior;}
});

test('preview durations honor regional digits, rounding and missing metadata without reordering entries',()=>{
  const rows=previewRows({entries:[
    {index:7,title:'Round up',duration:59.6},
    {index:2,title:'Pad seconds',duration:65},
    {index:9,title:'Zero',duration:0},
    {index:1,title:'Unknown',duration:null},
    {index:4,title:'Invalid',duration:-1},
    {index:6,title:'Invalid string',duration:'65'},
  ]});
  const prior=globalThis.OC;
  try{
    for(const [locale,expected] of [
      ['en_US',['1:00','1:05','0:00','','','']],
      ['de_DE',['1:00','1:05','0:00','','','']],
      ['ar_EG',['١:٠٠','١:٠٥','٠:٠٠','','','']],
      ['invalid_locale_!',['1:00','1:05','0:00','','','']],
    ]){
      globalThis.OC={getLocale:()=>locale};
      assert.deepEqual(rows.map(previewMeta),expected);
      assert.deepEqual(rows.map(row=>row.index),[7,2,9,1,4,6]);
    }
  }finally{if(prior===undefined)delete globalThis.OC;else globalThis.OC=prior;}
});

test('direct manifest detection requires the live Core capability and exact payload',async()=>{
  const {isRawManifestLink,rawManifestAvailable}=await import('../src/link-first-dialog.mjs');
  for(const url of ['https://example.org/one.m3u8','https://example.org/two.MPD?token=fixture'])
    assert.equal(isRawManifestLink(url),true);
  for(const url of ['https://example.org/watch?file=one.m3u8','https://user@example.org/one.m3u8','file:///one.mpd','https://example.org/one.mpd/'])
    assert.equal(isRawManifestLink(url),false);
  const row={name:'n-m3u8dl-re',installed:true,enabled:true,available:true};
  assert.ok(rawManifestAvailable([row]));
  for(const inventory of [null,[],[{...row,enabled:false}],[{...row,installed:false}],[{...row,available:false}]])
    assert.equal(rawManifestAvailable(inventory),false);
  const url='https://example.org/one.m3u8';
  const options={kind:'video',manifestEngine:'n-m3u8dl-re',container:'mkv'};
  assert.deepEqual(filesJobRequest(url,'Movies','720',false,options),{
    url,engine:'n-m3u8dl-re',content_type:'video',folder:'Movies',overrides:{quality:'720p',container:'mkv'},
  });
  assert.throws(()=>filesJobRequest(url,null,'best',true,options));
  assert.throws(()=>filesJobRequest(url,null,'best',false,{...options,container:'webm'}));
  assert.throws(()=>filesJobRequest(url,null,'best',false,{...options,subtitles:true}));
});


test('only complete positively typed audio playlists hide video controls',()=>{
  const preview={kind:'playlist',playlist_media_kind:'audio',offset:0,has_more:false,entries:[{index:1}],entry_count:1};
  assert.equal(audioPlaylistPreview(preview),true);
  for(const change of [{playlist_media_kind:null},{has_more:true},{offset:24},{entry_count:2},{entries:[]}])assert.equal(audioPlaylistPreview({...preview,...change}),false);
  const job=filesJobRequest('https://example.org/music',null,'128',true,{kind:'playlist',selectedIndices:[1]});
  assert.equal(job.content_type,'audio');assert.equal(job.overrides.playlist_items,'1');assert.equal(job.overrides.format,'bestaudio[abr<=128]');
  assert.match(dialog,/const audio=kind==='audio'\|\|audioCollection/);
});


test('partial media selections use the real Core bounds; full playlist clears any default filter',()=>{
  const indices=Array.from({length:110},(_,i)=>9890+i);
  assert.equal(mediaPlaylistIndices(indices),'9890-9999');
  assert.throws(()=>mediaPlaylistIndices([10000]));
  assert.throws(()=>mediaPlaylistIndices(Array.from({length:300},(_,i)=>i*2+1)));
  assert.equal(playlistIndices([10000]),'10000','torrent retains larger indices');
  const full=filesJobRequest('https://example.org/playlist',null,'best',false,{kind:'playlist',selectedIndices:[1,2],wholePlaylist:true});
  assert.equal(full.overrides.allow_playlist,true);assert.equal(full.overrides.playlist_items,'');
  assert.throws(()=>filesJobRequest('https://example.org/channel',null,'best',false,{kind:'channel',selectedIndices:[1],wholePlaylist:true}));
  assert.throws(()=>filesJobRequest('https://example.org/playlist',null,'best',false,{kind:'playlist',selectedIndices:[],wholePlaylist:true}));
  assert.ok(dialog.includes("if(type==='playlist')playlistAutoSelect=false"));
  assert.ok(dialog.includes('All playlist items, including unloaded entries. Loaded selection: {summary}'));
});

test('whole-playlist checkbox does not imply unseen entries after manual rechecking',()=>{
  assert.match(dialog,/const loadedOnly=type==='playlist'&&!filter\?\.value\.trim\(\)&&!bbdownPlaylistPreview\(preview\)&&!playlistAutoSelect&&previewNextOffset!==null&&allLoaded/);
  assert.match(dialog,/bulkCheck.checked=allLoaded&&!loadedOnly/);
  assert.match(dialog,/bulkCheck.indeterminate=loadedOnly\|\|/);
});

test('dialog is leavable without downloading in every state (Cancel, backdrop, Escape)',()=>{
  // Cancel is available after entry; empty link exits via backdrop or Escape.
  assert.match(dialog,/const cancel=e\('button',t\('downloader_bridge', 'Cancel'\),'dl-cancel'\)/);
  assert.match(dialog,/cancel\.type='button'/);
  assert.match(dialog,/buttons\.append\(cancel,download\)/);
  assert.match(dialog,/buttons\.hidden=!linkActionsVisible\(\[url\.value\]\)/);
  assert.match(dialog,/cancel\.addEventListener\('click',\(\)=>dialog\.close\(\)\)/);
  assert.match(dialog,/isBackdropClick\(dialog,event\)\)dialog\.close\(\)/);
  assert.match(dialog,/event\.key==='Escape' && dialog\.open/);
  // Backdrop detection: only clicks on the dialog element outside its frame.
  const fake={getBoundingClientRect:()=>({left:100,right:500,top:100,bottom:400})};
  assert.equal(isBackdropClick(fake,{target:fake,clientX:50,clientY:200}),true);
  assert.equal(isBackdropClick(fake,{target:fake,clientX:300,clientY:450}),true);
  assert.equal(isBackdropClick(fake,{target:fake,clientX:300,clientY:200}),false);
  assert.equal(isBackdropClick(fake,{target:{},clientX:50,clientY:200}),false);
  // Library, Dashboard and verification modals follow the same rule.
  for(const name of ['library.ts','dashboard.ts','manual-verification.mjs']){
    const src=readFileSync(new URL('../src/'+name,import.meta.url),'utf8');
    assert.match(src,/getBoundingClientRect\(\)/,name+' backdrop');
    assert.match(src,/event\.key\s*===\s*'Escape'/,name+' escape');
  }
});

test('direct raster image shows its own thumbnail, other direct files do not',()=>{
  assert.equal(directImageThumbnail('https://example.org/pic.png','image/jpeg'),'https://example.org/pic.png');
  assert.equal(directImageThumbnail('https://example.org/pic.webp','image/webp'),'https://example.org/pic.webp');
  assert.equal(directImageThumbnail('https://example.org/pic.svg','image/svg+xml'),null);
  assert.equal(directImageThumbnail('http://example.org/pic.png','image/png'),null);
  assert.equal(directImageThumbnail('https://example.org/file.zip','application/zip'),null);
  assert.equal(directImageThumbnail('https://user:pass@example.org/pic.png','image/png'),null);
  assert.equal(directImageThumbnail('https://example.org/pic.png',null),null);
  assert.match(dialog,/directImageThumbnail\(inspectedUrl,metadata\?\.mime\)/);
  assert.match(dialog,/dl-direct-thumbnail/);
  assert.match(dialog,/img\.addEventListener\('error',\(\)=>img\.remove\(\),\{once:true\}\)/);
});

test('428: filtered master selection preserves hidden items across filter changes',()=>{
  const files=torrentRows({files:[
    {index:1,path:'a.mp3',size_bytes:10},
    {index:2,path:'b.jpg',size_bytes:20},
    {index:3,path:'c.mp3',size_bytes:30},
  ]});
  let selected=new Set(files.map(row=>row.index));
  const audio=torrentMatches(files,'','name',{extensions:new Set(['.mp3'])});
  const image=torrentMatches(files,'','name',{extensions:new Set(['.jpg'])});
  selected=chooseFiltered(selected,audio,false);
  assert.deepEqual([...selected],[2]);
  assert.equal(torrentSelectedBytes(files,selected),20);
  selected=chooseFiltered(selected,image,false);
  assert.equal(selected.size,0);
  selected=chooseFiltered(selected,audio,true);
  selected=chooseFiltered(selected,image,true);
  assert.equal(torrentSelectedBytes(files,selected),60);
  assert.equal(selected.size,3);
  assert.match(dialog,/folderRow\(t\('downloader_bridge', 'All files'\),matches,manifestFiles\)/);
});

test('429: action row absent only in the single empty unexpanded state',()=>{
  assert.equal(linkActionsVisible(['']),false);
  assert.equal(linkActionsVisible(['   ']),false);
  assert.equal(linkActionsVisible(['https://example.org/file.zip']),true);
  assert.equal(linkActionsVisible(['','']),true);
  assert.equal(linkActionsVisible([''],true),true);
  assert.equal(linkActionsVisible(['']),false);
});
