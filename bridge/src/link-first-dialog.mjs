import {isMangaTitle,directoryPage,createChapterPicker} from './chapter-picker.mjs';
import {previewDay,filterLoadedRows} from './preview-filters.mjs';
import {appendCookieRequirementHint} from './cookie-remedy.mjs';
import {filesJobRequest, isTelegramSource, validGalleryIdentity, galleryIdentityList, MAX_GALLERY_SELECTION, mediaPlaylistIndices, torrentFileIndices, remoteTorrentSource} from './files-dialog-payload.mjs';
import {DOWNLOAD_QUEUED_MESSAGE, pickerAmount as sizeLabel, localizedNumber, regionalCollator, regionalLocale, t} from './download-labels.mjs';

const PAGE = 24;
const MAX = 100;
const MAX_OFFSET = 100000;
const MAX_GALLERY_OFFSET = 1000;
const DIRECT = /\.(?:zip|7z|rar|pdf|epub|cbz|iso|exe|dmg|apk|tar|gz|csv|json|dat|bin|txt|mp3|flac|wav|m4a|mp4|mkv|webm|png|jpe?g|gif|webp)$/i;
const TORRENT = /\.torrent$/i;
const CHANNEL = /\/(?:channels?|series|shows|seasons|users?|@[^/]+\/(?:videos|streams))(?:\/|$)/i;
const GALLERY = /\/(?:albums?|galleries|photos)(?:\/|$)/i;
const MANGA = /\/(?:manga|comics?|chapters?)(?:\/|$)/i;

export function looksLikeDirectFile(url) {
  try {
    const parsed = new URL(url);
    return ['http:', 'https:'].includes(parsed.protocol) && DIRECT.test(parsed.pathname);
  } catch { return false; }
}
// A file-shaped link is a routing hint, not proof that the remote manifest
// exists or contains playable tracks. Only Core's signed inventory can offer it.
export function isRawManifestLink(url) {
  try {
    const p=new URL(url);
    return ['http:','https:'].includes(p.protocol)&&!p.username&&!p.password&&/\.(m3u8|mpd)$/i.test(p.pathname);
  } catch {return false;}
}
export function rawManifestAvailable(inventory) {
  return Array.isArray(inventory)&&inventory.some(row=>row?.name==='n-m3u8dl-re'
    &&row.installed===true&&row.enabled===true&&row.available===true);
}
export function audioPlaylistPreview(preview) {
  return preview?.kind==='playlist'&&preview.playlist_media_kind==='audio'&&
    preview.offset===0&&preview.has_more===false&&Array.isArray(preview.entries)&&preview.entries.length>0&&
    (preview.entry_count==null||preview.entry_count===preview.entries.length);
}
export function bbdownPlaylistPreview(preview) {
  return preview?.kind==='playlist' && preview.extractor==='BiliBili' &&
    preview.bbdown_engine==='bbdown' && Array.isArray(preview.entries) && preview.entries.length>0 &&
    preview.entries.every(row=>Number.isInteger(row?.index)&&row.index>=1&&row.index<=9999);
}
export function bbdownAvailable(inventory) {
  return Array.isArray(inventory)&&inventory.some(row=>row?.name==='bbdown' &&
    row.installed===true&&row.enabled===true&&row.available===true);
}
function manifestPreview(preview) {
  return preview?.kind==='video'&&preview.manifest_engine==='n-m3u8dl-re';
}
export function recordingPreview(preview) {
  return preview?.kind==='video' && preview.recording_engine==='streamlink'
    && preview.is_live!==false && (preview.live_status==null||preview.live_status==='is_live')
    && (preview.is_live===true||preview.live_status==='is_live');
}
export function classifyPreview(url, preview) {
  const input = url.trim();
  if (/^magnet:\?/i.test(input) || (() => {
    try { return TORRENT.test(new URL(input).pathname); } catch { return false; }
  })()) return 'torrent';
  // A file-shaped URL remains a direct file even if a generic preview guesses video.
  if (looksLikeDirectFile(input)) return 'direct';
  if (!preview || typeof preview !== 'object') return 'unsupported';
  if (preview.kind === 'direct') return 'direct';
  if (preview.kind === 'original') return Number.isInteger(preview.original_item_count)
    && preview.original_item_count>=1 && preview.original_item_count<=20 ? 'original' : 'unsupported';
  if (preview.kind === 'playlist' && Array.isArray(preview.entries)) {
    if(preview.extractor==='gallery-dl')return galleryPreviewIsSelectable(preview)?(preview.chapter_cbz===true?'manga':'gallery'):'unsupported';
    const path = new URL(input).pathname;
    if (MANGA.test(path)) return 'manga';
    if (GALLERY.test(path)) return 'gallery';
    if (CHANNEL.test(path)) return 'channel';
    return 'playlist';
  }
  if (preview.kind === 'video') {
    if(recordingPreview(preview))return 'video';
    const formats = Array.isArray(preview.formats) ? preview.formats : [];
    // A missing or blank codec field is unknown, never proof of video/audio.
    // Check every format: modern split streams have separate video-only formats.
    const realCodec = codec => typeof codec === 'string' && codec.trim() !== ''
      && codec.toLowerCase() !== 'none';
    if (formats.some(item => item && realCodec(item.vcodec))) return 'video';
    if (formats.some(item => item && realCodec(item.acodec))) return 'audio';
    // No usable format identified: a generic video guess is not sufficient.
    return 'direct';
  }
  return 'unsupported';
}
// Core returns the same 422 for different failures. Classify only with a
// stable preview reason code; free-text errors and HTTP status cannot prove why.
export function isValidSourceLink(input) {
  const value = input.trim();
  if (/^magnet:\?/i.test(value)) return true;
  if (!/^https?:\/\//i.test(value)) return false;
  try {
    const parsed = new URL(value);
    return ['http:', 'https:'].includes(parsed.protocol) && Boolean(parsed.hostname)
      && !parsed.username && !parsed.password;
  } catch { return false; }
}
export function classifyLinkFailure(input, failure = null) {
  if (!isValidSourceLink(input)) return 'malformed';
  switch (failure?.reasonCode) {
    case 'malformed_link': return 'malformed';
    case 'unsupported_domain':
    case 'item_not_found':
    case 'not_media':
    case 'cookie_auth_required':
    case 'could_not_check':
      return failure.reasonCode;
    default: return 'could_not_check';
  }
}
export function linkFailureMessage(cause) {
  switch (cause) {
    case 'malformed': return t('downloader_bridge', 'Paste a valid HTTP(S) link or magnet URI.');
    case 'unsupported_domain':
      return t('downloader_bridge', 'This link is not supported. Try a direct file link or another media link.');
    case 'item_not_found':
      return t('downloader_bridge', 'This link no longer exists. It may have been deleted or made private.');
    case 'not_media':
      return t('downloader_bridge', 'Nothing downloadable was found at this link. Ordinary web pages cannot be downloaded here.');
    default: return t('downloader_bridge', 'Could not check this link. Try again.');
  }
}

export function chooseFiltered(indices, matching, checked) {
  const next = new Set(indices);
  for (const item of matching) {
    if (checked) next.add(item.index);
    else next.delete(item.index);
  }
  return next;
}
export function galleryPreviewIsSelectable(preview, allowEmpty=false) {
  return preview?.extractor==='gallery-dl'&&preview.kind==='playlist'&&
    Array.isArray(preview.entries)&&(allowEmpty||preview.entries.length>0)&&
    preview.entries.every(row=>Number.isInteger(row?.index)&&row.index>=1&&
      row.index<=MAX_GALLERY_OFFSET+MAX&&validGalleryIdentity(row.selection_id));
}
export function selectedGalleryIdentities(rows, selected) {
  const matches=rows.filter(row=>selected.has(row.index));
  if(matches.length!==selected.size)throw new Error('Gallery selection is no longer available.');
  return galleryIdentityList(matches.map(row=>row.selection_id));
}
export function previewRows(preview) {
  if (!preview || !Array.isArray(preview.entries)) return [];
  // Each Core page carries its absolute, one-based extractor indices. Its
  // original source order is authoritative; timestamps must never re-sort it.
  return preview.entries.filter(item => Number.isInteger(item.index) && item.index >= 1 && item.index <= MAX_OFFSET+MAX)
    .map(item => ({
      index: item.index,
      ...(validGalleryIdentity(item.selection_id)?{selection_id:item.selection_id}:{}),
      title: typeof item.title === 'string' ? item.title.slice(0,500) : t('downloader_bridge', 'Untitled'),
      subtitle: typeof item.subtitle === 'string' ? item.subtitle.slice(0,200) : '',
      thumbnail: safeThumbnail(item.thumbnail),
      size_bytes: Number.isSafeInteger(item.size_bytes) && item.size_bytes >= 0 ? item.size_bytes : null,
      size_estimate_bytes: Number.isSafeInteger(item.size_estimate_bytes) && item.size_estimate_bytes >= 0 ? item.size_estimate_bytes : null,
      duration: typeof item.duration === 'number' && Number.isFinite(item.duration) && item.duration >= 0 ? item.duration : null,
      timestamp: typeof item.timestamp === 'number' && Number.isFinite(item.timestamp) && item.timestamp >= 0 ? item.timestamp : null,
      upload_date: typeof item.upload_date === 'string' && /^\d{8}$/.test(item.upload_date) ? item.upload_date : null,
      is_live: (item.is_live === true || item.live_status === 'is_live') ? true
        : item.is_live === false ? false : null,
    }));
}
function safeThumbnail(value) {
  if(typeof value!=='string' || value.length>4096)return null;
  try {
    const parsed=new URL(value);
    return ['http:','https:'].includes(parsed.protocol) && parsed.hostname && !parsed.username && !parsed.password
      ? value : null;
  } catch {return null;}
}
const DIRECT_IMAGE_MIMES=new Set(['image/jpeg','image/png','image/gif','image/webp','image/avif']);
/**
 * A direct file that Core HEAD inspection identifies as a raster image is its
 * own thumbnail. Only https URLs are rendered (matching the bridge CSP image
 * policy and media thumbnails, which load directly from the source host);
 * SVG is excluded because it can carry script.
 */
export function directImageThumbnail(url, mime) {
  if(typeof mime!=='string' || !DIRECT_IMAGE_MIMES.has(mime.trim().toLowerCase()))return null;
  const safe=safeThumbnail(url);
  if(!safe)return null;
  try { return new URL(safe).protocol==='https:' ? safe : null; } catch { return null; }
}
/** True when a click landed on the dialog backdrop, outside its frame. */
export function isBackdropClick(dialog, event) {
  if(!dialog || !event || event.target!==dialog)return false;
  const rect=dialog.getBoundingClientRect();
  return event.clientX<rect.left || event.clientX>rect.right
    || event.clientY<rect.top || event.clientY>rect.bottom;
}
export function appendPreviewPage(current, response, offset) {
  const existing=new Set(current.map(row=>row.index));
  const gallery=response?.extractor==='gallery-dl';
  const identities=new Set(current.map(row=>row.selection_id).filter(Boolean));
  const fresh=previewRows(response).filter(row=>{
    if(existing.has(row.index))return false;
    if(gallery){
      if(!validGalleryIdentity(row.selection_id)||identities.has(row.selection_id))return false;
      identities.add(row.selection_id);
    }
    existing.add(row.index);
    return true;
  });
  const maxOffset=gallery?MAX_GALLERY_OFFSET:MAX_OFFSET;
  const nextOffset=response?.has_more===true && Number.isInteger(response.next_offset) &&
    response.next_offset>offset && response.next_offset<=maxOffset ? response.next_offset : null;
  return {rows:[...current,...fresh],fresh,nextOffset};
}
/** Format preview dates using Nextcloud's regional locale, without changing source order. */
export function localizedPreviewDate(value) {
  let date;
  if (typeof value === 'string' && /^\d{8}$/.test(value)) {
    const year=Number(value.slice(0,4)), month=Number(value.slice(4,6)), day=Number(value.slice(6,8));
    date=new Date(Date.UTC(year,month-1,day));
    if (date.getUTCFullYear()!==year || date.getUTCMonth()!==month-1 || date.getUTCDate()!==day) return '';
  } else if (typeof value === 'number' && Number.isFinite(value) && value>=0) {
    date=new Date(value*1000);
  } else {
    return '';
  }
  if (!Number.isFinite(date.getTime())) return '';
  return new Intl.DateTimeFormat(regionalLocale(Intl.DateTimeFormat),{dateStyle:'medium',timeZone:'UTC'}).format(date);
}

export function previewMeta(row) {
  const meta=[];
  const date=localizedPreviewDate(row.upload_date) || localizedPreviewDate(row.timestamp);
  if(date)meta.push(date);
  if(row.size_bytes!==null)meta.push(sizeLabel(row.size_bytes));
  else if(row.size_estimate_bytes!==null)meta.push(t('downloader_bridge', 'About {size}', {size:sizeLabel(row.size_estimate_bytes)}));
  if(row.duration!==null){
    const seconds=Math.round(row.duration);
    const minutes=Math.floor(seconds/60);
    meta.push(localizedNumber(minutes,0,false)+':'+(seconds%60<10?localizedNumber(0,0,false):'')+localizedNumber(seconds%60,0,false));
  }
  return meta.join(' · ');
}
/** Core returns already validated relative paths and one-based aria2 file indices. */
export function torrentRows(manifest) {
  if(!manifest || !Array.isArray(manifest.files))return [];
  const seen=new Set();
  return manifest.files.filter(item=>{
    if(!Number.isInteger(item?.index) || item.index<1 || seen.has(item.index) ||
       !Number.isSafeInteger(item.size_bytes) || item.size_bytes<0 ||
       typeof item.path!=='string' || !item.path || item.path.startsWith('/') ||
       item.path.split('/').some(piece=>!piece || piece==='.' || piece==='..'))return false;
    seen.add(item.index);return true;
  }).map(item=>({
    index:item.index,path:item.path,
    name:typeof item.name==='string' && item.name ? item.name : item.path.split('/').at(-1),
    size_bytes:item.size_bytes,
  }));
}
function torrentExtension(item){
  const dot=item.name.lastIndexOf('.');
  return dot>0 && dot<item.name.length-1 ? item.name.slice(dot).toLowerCase() : '';
}
export function torrentMatches(files, query='', order='name', criteria={}, direction='asc') {
  const q=query.trim().toLowerCase();
  const pathTerm=(criteria.path||'').trim().toLowerCase();
  // An omitted type criterion is unrestricted; an explicitly empty set matches nothing.
  const extensions=criteria.extensions;
  const minBytes=Number.isFinite(criteria.minBytes) ? criteria.minBytes : 0;
  const maxBytes=Number.isFinite(criteria.maxBytes) ? criteria.maxBytes : Infinity;
  const sign=direction==='desc' ? -1 : 1;
  const compare=regionalCollator().compare;
  return files.filter(item=>item.name.toLowerCase().includes(q)
    && (!(extensions instanceof Set) || extensions.has(torrentExtension(item)))
    && item.size_bytes>=minBytes && item.size_bytes<=maxBytes
    && (!pathTerm || item.path.split('/').slice(0,-1)
      .some(segment=>segment.toLowerCase().includes(pathTerm))))
    .sort((a,b)=>sign*(order==='size'
      ? a.size_bytes-b.size_bytes || compare(a.name,b.name) || compare(a.path,b.path)
      : compare(a.name,b.name) || compare(a.path,b.path)));
}
/** Selected bytes are computed against the full folder manifest, not the visible filter result. */
export function torrentSelectedBytes(files, selected) {
  return files.reduce((sum,item)=>sum+(selected.has(item.index)?item.size_bytes:0),0);
}
export function torrentTree(files) {
  const root={folders:new Map(),files:[]};
  for(const file of files){
    const parts=file.path.split('/');
    let current=root;
    for(const part of parts.slice(0,-1)){
      if(!current.folders.has(part))current.folders.set(part,{folders:new Map(),files:[]});
      current=current.folders.get(part);
    }
    current.files.push(file);
  }
  return root;
}

const e = (tag, text='', cls='') => {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  if (cls) item.className = cls;
  return item;
};
function labeled(name, input) {
  const result = e('label', name, 'dl-label');
  result.append(input);
  return result;
}
function pick(choices, value) {
  const select = e('select', '', 'dl-input');
  for (const [id, text] of choices) {
    const item = e('option', text); item.value = id; select.append(item);
  }
  select.value = value;
  return select;
}
export function shouldDisableSubtitleLanguage(checked, audioOnly, languagesAvailable) {
  return !checked || audioOnly || !languagesAvailable;
}
/** Honest count and byte summary for selectable non-torrent media entries. */
export function previewSelectionSummary(rows, selected) {
  let count=0, withSize=0, approximate=0, missing=0, bytes=0;
  for(const row of rows){
    if(!selected.has(row.index))continue;
    count++;
    const exact=Number.isSafeInteger(row.size_bytes) && row.size_bytes>=0;
    const estimate=!exact && Number.isSafeInteger(row.size_estimate_bytes) && row.size_estimate_bytes>=0;
    const amount=exact?row.size_bytes:estimate?row.size_estimate_bytes:null;
    if(amount===null || !Number.isSafeInteger(bytes+amount)){missing++;continue;}
    bytes+=amount;withSize++;
    if(estimate)approximate++;
  }
  const parts=[t('downloader_bridge', '{selected} of {total} selected', {
    selected:localizedNumber(count),total:localizedNumber(rows.length),
  })];
  if(!count)return parts[0]+' · '+t('downloader_bridge', '{size} selected', {size:sizeLabel(0)});
  if(withSize){
    const values={size:sizeLabel(bytes),count:localizedNumber(withSize)};
    parts.push(approximate
      ? (withSize===1?t('downloader_bridge', 'About {size} for {count} sized item', values):t('downloader_bridge', 'About {size} for {count} sized items', values))
      : (withSize===1?t('downloader_bridge', '{size} for {count} sized item', values):t('downloader_bridge', '{size} for {count} sized items', values)));
  }
  if(missing)parts.push(missing===1
    ? t('downloader_bridge', 'size unknown for {count} item', {count:localizedNumber(missing)})
    : t('downloader_bridge', 'size unknown for {count} items', {count:localizedNumber(missing)}));
  return parts.join(' · ');
}

export function dialogDirection(language, bodyDirection) {
  return /^(ar|fa|he|iw|ur|ps|sd|ug|yi|dv|ckb)(?:[-_]|$)/i.test(language)
    || bodyDirection === 'rtl' ? 'rtl' : 'ltr';
}

export function linkActionsVisible(links, expanded=false) {
  return expanded || links.length!==1 || Boolean(links[0]?.trim());
}

export function showLinkDialog({folder, suggested = '', api, notify, queued}) {
  const dialog = e('dialog', '', 'dl-dialog dl-link-dialog');
  // Nextcloud may set direction on the body while the document lang is RTL.
  dialog.dir = dialogDirection(document.documentElement.lang,getComputedStyle(document.body).direction);
  dialog.setAttribute('aria-modal','true');
  const form = e('form');
  form.method='dialog';
  dialog.setAttribute('aria-label',t('downloader_bridge', 'Download link'));
  const line = e('div', '', 'dl-link-line');
  const url = e('input', '', 'dl-input');
  url.type='text'; url.inputMode='url'; url.autocomplete='url'; url.spellcheck=false;
  url.placeholder=t('downloader_bridge', 'Paste a link…'); url.value=suggested;
  url.setAttribute('aria-label',t('downloader_bridge', 'Source link'));
  const spinner=e('span','', 'dl-detect-spinner');spinner.hidden=true;
  spinner.setAttribute('role','status');spinner.setAttribute('aria-label',t('downloader_bridge', 'Detecting link content'));
  line.append(url,spinner);
  const status=e('p','', 'dl-muted dl-detect-status');
  status.setAttribute('aria-live','polite');
  status.hidden=true;
  const connectionHelp=e('div','','dl-connection-help');
  connectionHelp.setAttribute('role','status');
  connectionHelp.setAttribute('aria-live','polite');
  const details=e('section', '', 'dl-detected');
  details.hidden=true;
  const buttons=e('div','','dl-buttons');
  const cancel=e('button',t('downloader_bridge', 'Cancel'),'dl-cancel');
  cancel.type='button';
  const download=e('button',t('downloader_bridge', 'Download'),'dl-primary');
  download.type='submit';download.hidden=true;
  buttons.append(cancel,download);
  buttons.hidden=!linkActionsVisible([url.value]);
  form.append(line,status,connectionHelp,details,buttons);
  dialog.append(form);
  document.body.append(dialog);
  dialog.showModal();
  url.focus();

  let closed=false, generation=0, timer=0;
  let kind='unsupported', preview=null, choices=[], selected=new Set(), limit=Infinity;
  let previewNextOffset=null, playlistAutoSelect=true, torrentSource='none', torrentDigest, manifestFiles=[];
  let quality=null, audioOnly=null, subtitles=null, subtitleLanguage=null, container=null;
  let subtitleLanguagesAvailable=false;
  let cbz=null, pageChoice=null, filter=null, dateFrom=null, dateTo=null, dateFrame=null, bulkCheck=null, audioCollection=false;
  let observation=null, currentUrl='', busy=false, headBusy=false;
  let lastSubmissionPayload=null, lastSubmissionId=null;
  let chapterPicker=null;const batchIds=new Map();
  let filesConnection='checking';
  function explainFilesConnection(text){
    connectionHelp.replaceChildren(e('p',text));
    const link=e('a',t('downloader_bridge', 'Open Downloader settings'));
    link.href=(typeof window === 'object' && window.OC?.generateUrl
      ? window.OC.generateUrl('/settings/user/downloader') : '/settings/user/downloader');
    connectionHelp.append(link);
  }
  const settings=api('/settings').then(value=>{
    if(closed)return value;
    if(value?.app_password_configured===true){
      filesConnection='ready';
      connectionHelp.replaceChildren();
    }else{
      filesConnection='missing';
      explainFilesConnection(t('downloader_bridge', 'Connect your Nextcloud Files in Downloader settings before starting a download.'));
    }
    refreshSubmit();
    return value;
  }).catch(()=>{
    if(!closed){
      filesConnection='unavailable';
      explainFilesConnection(t('downloader_bridge', 'Could not check your Files connection. Open Downloader settings to reconnect or retry.'));
      refreshSubmit();
    }
    return {default_video_quality:'best',default_audio_quality:'best'};
  });
  const close=()=>{closed=true;generation++;clearTimeout(timer);observation?.disconnect();chapterPicker?.dispose();dialog.remove();};
  dialog.addEventListener('close',close,{once:true});
  // Every dialog state (Paste a link, direct file, selection, error) must be
  // leavable without downloading: Cancel when expanded, backdrop click, Escape.
  cancel.addEventListener('click',()=>dialog.close());
  dialog.addEventListener('click',event=>{
    if(isBackdropClick(dialog,event))dialog.close();
  });
  dialog.addEventListener('keydown',event=>{
    if(event.key==='Escape' && dialog.open){
      event.preventDefault();event.stopPropagation();dialog.close();
    }
  });
  const message=(text)=>{status.textContent=text;status.hidden=!text;};
  function showCookieRequirement(value) {
    const generateUrl=path=>window.OC?.generateUrl ? window.OC.generateUrl(path) : path;
    status.replaceChildren();
    appendCookieRequirementHint(status,value,generateUrl);
    status.hidden=false;
  }
  function showTelegramRequirement(){
    const generateUrl=path=>globalThis.window?.OC?.generateUrl ? globalThis.window.OC.generateUrl(path) : path;
    const link=e('a',t('downloader_bridge', 'here'));
    link.href=generateUrl('/settings/user/downloader')+'#downloader-telegram-personal';
    status.replaceChildren(document.createTextNode(t('downloader_bridge', 'This Telegram post needs a connected account. Connect it')+' '),link,document.createTextNode('.'));
    status.hidden=false;
  }
  const identityGallery=()=>preview?.extractor==='gallery-dl'&&(kind==='gallery'||(kind==='manga'&&preview.chapter_cbz===true));
  function wholePlaylistSelected(){
    if(kind!=='playlist'||bbdownPlaylistPreview(preview)||!playlistAutoSelect||!choices.length||
      !choices.every(row=>selected.has(row.index)))return false;
    if(previewNextOffset!==null)return true;
    try{mediaPlaylistIndices([...selected]);return false;}catch{return true;}
  }
  const available=()=>!busy && !headBusy && filesConnection==='ready' && kind!=='unsupported' && (kind!=='torrent'||torrentSource!=='none') && !(kind==='manga' && cbz?.checked&&!identityGallery());
  function refreshSubmit(){
    const count=details.querySelector('.dl-picker-count');
    let validIdentity=true;
    if(identityGallery()&&selected.size){
      try{selectedGalleryIdentities(choices,selected);}catch{validIdentity=false;}
    }
    let validPlaylist=true;
    if(!identityGallery()&&['playlist','channel','gallery','manga'].includes(kind)&&selected.size&&!wholePlaylistSelected()){
      try{mediaPlaylistIndices([...selected]);}catch{validPlaylist=false;}
    }
    if(kind==='torrent'&&selected.size){
      try{torrentFileIndices([...selected]);}catch{validPlaylist=false;}
      if(count&&!validPlaylist)count.textContent+=' · '+t('downloader_bridge', 'Select fewer separate items.');
    }
    if(count && kind!=='torrent'){
      count.textContent=previewSelectionSummary(choices,selected);
      if(wholePlaylistSelected())count.textContent=t('downloader_bridge','All playlist items, including unloaded entries. Loaded selection: {summary}',{summary:count.textContent});
      else if(kind==='playlist'&&previewNextOffset!==null&&!bbdownPlaylistPreview(preview))count.textContent=t('downloader_bridge','Selected loaded items only: {summary}',{summary:count.textContent});
      if(!validPlaylist)count.textContent+=' · '+t('downloader_bridge','Select fewer separate items or choose the whole playlist.');
      if(!validIdentity)count.textContent+=' · '+t('downloader_bridge', 'Select up to {limit} distinct files.', {limit:localizedNumber(MAX_GALLERY_SELECTION)});
    }
    download.disabled=!available() || !validIdentity || !validPlaylist || (kind==='manga-series'&&!chapterPicker?.canSubmit()) || (['playlist','channel','gallery','manga','torrent'].includes(kind) && selected.size===0);
    download.hidden=kind==='unsupported' || (kind==='torrent' && torrentSource==='none');
  }
  function mediaControls(settingsValue, soundOnly=false, checkbox=true, recording=false) {
    const media=e('div','','dl-media-row');
    if (checkbox) {
      audioOnly=e('input'); audioOnly.type='checkbox'; audioOnly.checked=false;
      const toggle=e('label','','dl-audio-toggle');
      toggle.append(audioOnly,e('span',t('downloader_bridge', 'Audio only')));media.append(toggle);
    } else audioOnly=null;
    const qualityPicker=pick([], 'best');
    quality=qualityPicker;
    const update=()=>{
      const audio=soundOnly || Boolean(audioOnly?.checked);
      const options=recording
        ? [['best',t('downloader_bridge', 'Best quality')],['1080','1080p'],['720','720p'],['480','480p']]
        : audio
        ? [['best',t('downloader_bridge', 'Best quality')],['192',t('downloader_bridge', 'Up to 192 kbps')],['128',t('downloader_bridge', 'Up to 128 kbps')],['small',t('downloader_bridge', 'Smallest audio')]]
        : [['best',t('downloader_bridge', 'Best quality')],['1080',t('downloader_bridge', 'Up to 1080p')],['720',t('downloader_bridge', 'Up to 720p')],['480',t('downloader_bridge', 'Up to 480p')]];
      qualityPicker.replaceChildren(...options.map(([value,label])=>{
        const node=e('option',label); node.value=value; return node;
      }));
      const desired=audio ? settingsValue.default_audio_quality : settingsValue.default_video_quality;
      qualityPicker.value=options.some(item=>item[0]===desired)?desired:'best';
    };
    audioOnly?.addEventListener('change',()=>{
      update();
      if(subtitles){
        subtitles.disabled=audioOnly.checked;
        subtitleLanguage.disabled=shouldDisableSubtitleLanguage(
          subtitles.checked,audioOnly.checked,subtitleLanguagesAvailable);
      }
    });
    update();
    qualityPicker.setAttribute('aria-label',t('downloader_bridge', 'Quality'));
    media.append(qualityPicker);
    return media;
  }
  function advancedVideo(subtitleLanguages=[], soundOnly=false) {
    const advanced=e('details','','dl-options');
    advanced.append(e('summary',t('downloader_bridge', 'Advanced')));
    const optionsRow=e('div','','dl-advanced-media-row');
    if(!soundOnly){
      subtitleLanguagesAvailable=subtitleLanguages.length>0;
      const subFrame=e('fieldset','','dl-subtitles-frame');
      subFrame.append(e('legend',t('downloader_bridge', 'Subtitles')));
      subtitles=e('input'); subtitles.type='checkbox';subtitles.checked=false;
      const subToggle=e('label','','dl-audio-toggle dl-subtitle-toggle');
      subToggle.append(subtitles,e('span',t('downloader_bridge', 'Download subtitles')));
      subFrame.append(subToggle);
      const system=(navigator.language||'en').split('-')[0].toLowerCase();
      subtitleLanguage=pick([['', t('downloader_bridge', 'System language ({language})', {language:system})],
        ...subtitleLanguages.filter(lang=>typeof lang==='string' && lang!==system)
          .slice(0,50).map(lang=>[lang,lang])], '');
      subtitleLanguage.disabled=true;
      subtitles.addEventListener('change',()=>{
        subtitleLanguage.disabled=shouldDisableSubtitleLanguage(
          subtitles.checked,Boolean(audioOnly?.checked),subtitleLanguagesAvailable);
      });
      subFrame.append(labeled(t('downloader_bridge', 'Subtitle language'),subtitleLanguage));
      if(!subtitleLanguagesAvailable)
        subFrame.append(e('small',t('downloader_bridge', 'No subtitles available.'),'dl-subtitles-unavailable'));
      optionsRow.append(subFrame);
    } else {subtitles=null;subtitleLanguage=null;}
    container=pick([], 'original');
    const setContainers=()=>{
      const audio=soundOnly||Boolean(audioOnly?.checked);
      const choices=audio
        ? [['original',t('downloader_bridge', 'Original format')],['m4a',t('downloader_bridge', 'Prefer M4A')],['webm',t('downloader_bridge', 'Prefer WebM')]]
        : [['original',t('downloader_bridge', 'Original format')],['mp4',t('downloader_bridge', 'Prefer MP4')],['webm',t('downloader_bridge', 'Prefer WebM')]];
      container.replaceChildren(...choices.map(([value,text])=>{
        const option=e('option',text);option.value=value;return option;
      }));
      container.value='original';
    };
    setContainers();
    audioOnly?.addEventListener('change',setContainers);
    optionsRow.append(labeled(t('downloader_bridge', 'Format'),container));
    advanced.append(optionsRow);
    return advanced;
  }
  function visibleRows(type){
    return filterLoadedRows(choices,filter?.value||'',dateFrom?.value||'',dateTo?.value||'',limit,
      {newestFirst:type==='channel'||type==='gallery'});
  }
  function updateBulk(type){
    if(!bulkCheck)return;
    const scope=visibleRows(type);
    bulkCheck.disabled=scope.length===0;
    const checked=scope.filter(row=>selected.has(row.index)).length;
    const allLoaded=scope.length>0&&checked===scope.length;
    // Manually rechecking visible rows does not opt into unseen playlist entries.
    const loadedOnly=type==='playlist'&&!filter?.value.trim()&&!bbdownPlaylistPreview(preview)&&!playlistAutoSelect&&previewNextOffset!==null&&allLoaded;
    bulkCheck.checked=allLoaded&&!loadedOnly;
    bulkCheck.indeterminate=loadedOnly||(checked>0&&checked<scope.length);
  }
  function drawRows(containerNode, type) {
    observation?.disconnect();
    containerNode.replaceChildren();
    const matching=visibleRows(type);
    if(dateFrame){
      dateFrame.hidden=!choices.some(row=>previewDay(row));
      dateFrame.style.display=dateFrame.hidden?'none':'';
    }
    updateBulk(type);
    if(!matching.length)containerNode.append(e('p',t('downloader_bridge', 'No entries match the current filter.'),'dl-muted'));
    for(const row of matching){
      const card=e('label','',type==='playlist'?'dl-playlist-item':'dl-grid-item');
      const check=e('input');check.type='checkbox';check.checked=selected.has(row.index);
      check.addEventListener('change',()=>{
        if(check.checked)selected.add(row.index);
        else{selected.delete(row.index);if(type==='playlist')playlistAutoSelect=false;}
        updateBulk(type);refreshSubmit();
      });
      const media=e('span','','dl-entry-media');
      if(row.thumbnail){
        const img=e('img'); img.src=row.thumbnail; img.alt=''; img.loading='lazy';
        media.append(img);
      }else media.append(e('span',t('downloader_bridge', 'Thumbnail unavailable'),'dl-entry-placeholder'));
      const title=e('span',row.title,'dl-entry-caption');
      if(row.subtitle) title.append(e('small',row.subtitle));
      const metadata=previewMeta(row);
      if(metadata)title.append(e('small',metadata));
      if(row.is_live)media.append(e('span',t('downloader_bridge', 'Live'),'dl-entry-live-badge'));
      if(type==='playlist'){
        const info=e('span','','dl-entry-details');
        info.append(title);
        card.append(check,media,info);
      }else{
        media.append(title);
        card.append(check,media);
      }
      containerNode.append(card);
    }
    if(previewNextOffset!==null && previewNextOffset<=MAX_OFFSET && matching.length<limit) {
      const sentinel=e('div',t('downloader_bridge', 'Loading additional entries…'),'dl-load-sentinel');
      containerNode.append(sentinel);
      if(typeof IntersectionObserver!=='undefined'){
        observation=new IntersectionObserver(entries=>{
          if(entries.some(entry=>entry.isIntersecting))void loadMore(containerNode,type);
        },{root:containerNode,rootMargin:'120px'});
        observation.observe(sentinel);
      }else{
        const more=e('button',t('downloader_bridge', 'Load next batch'));more.type='button';
        more.addEventListener('click',()=>{void loadMore(containerNode,type);});
        sentinel.replaceChildren(more);
      }
    }
  }
  async function loadMore(list, type) {
    const urlAtStart=currentUrl, token=generation, next=previewNextOffset;
    if(busy || !preview || next===null || next>MAX_OFFSET)return;
    busy=true;refreshSubmit();
    try {
      const gallery=identityGallery();
      const result=await api('/media-preview','POST',{url:urlAtStart,max_entries:PAGE,offset:next,
        ...(gallery?{engine:'gallery-dl'}:{})});
      if(token!==generation || urlAtStart!==currentUrl || closed)return;
      if(result.offset!==next || (gallery&&!galleryPreviewIsSelectable(result,true)) ||
         (type==='manga'&&gallery&&result.chapter_cbz!==true) ||
         (bbdownPlaylistPreview(preview)&&!bbdownPlaylistPreview(result)))
        throw new Error('Preview page did not match requested extractor or offset');
      const page=appendPreviewPage(choices,result,next);
      choices=page.rows;
      if(type==='playlist' && playlistAutoSelect)for(const row of page.fresh)selected.add(row.index);
      preview=result;
      previewNextOffset=page.nextOffset;
      busy=false;drawRows(list,type);
      message('');
    }catch(error){
      if(token===generation&&!closed)message(t('downloader_bridge', 'Could not load more items. Please try again.'));
    }finally{busy=false;refreshSubmit();}
  }
  function itemPicker(type, advanced) {
    const picker=e('div','','dl-picker');
    const operations=e('div','','dl-picker-controls');
    const selectedLabel=e('span','', 'dl-muted dl-picker-count');
    const selectAll=e('input');selectAll.type='checkbox';bulkCheck=selectAll;
    selectAll.checked=type==='playlist';
    if(type==='playlist'){
      selectAll.addEventListener('change',()=>{
        playlistAutoSelect=!filter.value.trim()&&selectAll.checked;
        selected=chooseFiltered(selected, visibleRows(type), selectAll.checked);
        drawRows(rows,type);refreshSubmit();
      });
      const action=e('label','','dl-audio-toggle');
      action.append(selectAll,e('span',bbdownPlaylistPreview(preview)
        ?t('downloader_bridge', 'Select all / none (loaded entries)')
        :t('downloader_bridge','Select all / none (whole playlist)')));
      operations.append(action);
      filter=e('input');filter.type='search';filter.placeholder=t('downloader_bridge', 'Filter loaded titles');
      filter.addEventListener('input',()=>{drawRows(rows,type);});
      operations.append(labeled(t('downloader_bridge', 'Filter loaded items'),filter));
    }else{
      // The single Advanced section owns all search/filter controls.
      const filters=e('fieldset','','dl-advanced-filters');
      filters.append(e('legend',t('downloader_bridge', 'Search / filter')));
      filter=e('input');filter.type='search';filter.placeholder=t('downloader_bridge', 'Filter loaded titles');
      filter.addEventListener('input',()=>{drawRows(rows,type);});
      filters.append(labeled(t('downloader_bridge', 'Filter loaded items'),filter));
      if(type==='channel'||type==='gallery'){
        dateFrame=e('fieldset','','dl-advanced-filters');
        dateFrame.append(e('legend',t('downloader_bridge','Publication date (loaded items)')));
        dateFrom=e('input');dateTo=e('input');dateFrom.type=dateTo.type='date';
        dateFrom.addEventListener('change',()=>drawRows(rows,type));dateTo.addEventListener('change',()=>drawRows(rows,type));
        dateFrame.append(labeled(t('downloader_bridge','Published from'),dateFrom),labeled(t('downloader_bridge','Published to'),dateTo));
        filters.append(dateFrame);
      }
      const count=pick([['all',t('downloader_bridge', 'All available')],...[25,50,100].map(value=>[String(value),localizedNumber(value)])], 'all');
      count.addEventListener('change',()=>{limit=count.value==='all'?Infinity:Number(count.value);drawRows(rows,type);});
      filters.append(labeled(t('downloader_bridge', 'Maximum visible items'),count));
      const action=e('label','','dl-audio-toggle');
      action.append(selectAll,e('span',t('downloader_bridge', 'Check / uncheck loaded items matching filter')));
      selectAll.checked=false;
      selectAll.addEventListener('change',()=>{
        const matching=visibleRows(type);
        selected=chooseFiltered(selected, matching, selectAll.checked);
        drawRows(rows,type);refreshSubmit();
      });
      filters.append(action);
      if(type==='manga'){
        cbz=e('input');cbz.type='checkbox';cbz.checked=true;
        const pack=e('label','','dl-audio-toggle');pack.append(cbz,e('span',t('downloader_bridge', 'Pack as a single CBZ file')));
        cbz.addEventListener('change',refreshSubmit);
        filters.append(pack);
        if(!identityGallery()){
          filters.append(e('p',t('downloader_bridge', 'Packing these pages into one comic book file is not available yet. Turn this off to download individual items.'),'dl-muted'));
          pageChoice=e('input');pageChoice.placeholder=t('downloader_bridge', 'Page selection is not available yet');pageChoice.disabled=true;
          filters.append(labeled(t('downloader_bridge', 'Pages'),pageChoice));
        }
      }
      advanced.append(filters);
    }
    operations.append(selectedLabel);
    picker.append(operations);
    const rows=e('div','',type==='playlist'?'dl-playlist-list':'dl-gallery-grid');
    picker.append(rows);
    drawRows(rows,type);return picker;
  }
  function torrentPicker() {
    const picker=e('div','','dl-picker dl-torrent-picker');
    let view='tree', order='name', direction='asc';
    // The choices are computed afresh for each manifest, including extensionless files.
    const compare=regionalCollator().compare;
    const availableExtensions=[...new Set(manifestFiles.map(torrentExtension))]
      .sort(compare);
    const extensions=new Set(availableExtensions);
    let minBytes=0, maxBytes=Infinity;

    const svgIcon=name=>{
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox','0 0 24 24');
      svg.setAttribute('class','dl-torrent-icon');
      svg.setAttribute('aria-hidden','true');
      const paths={
        tree:['M5 3v18','M5 6h6','M5 18h6','M11 3h9v6h-9z','M11 15h9v6h-9z'],
        list:['M4 6h16','M4 12h16','M4 18h16'],
        sort:['M7 4v16','M3 16l4 4 4-4','M17 20V4','M13 8l4-4 4 4'],
      };
      for(const d of paths[name]){
        const path=document.createElementNS('http://www.w3.org/2000/svg','path');
        path.setAttribute('d',d);svg.append(path);
      }
      return svg;
    };
    const iconButton=(name,title)=>{
      const button=e('button','','dl-torrent-icon-button');
      button.type='button';button.title=title;button.setAttribute('aria-label',title);
      button.append(svgIcon(name));return button;
    };

    const controls=e('div','','dl-torrent-controls');
    const viewControl=e('div','','dl-torrent-control');
    viewControl.append(e('span',t('downloader_bridge', 'View'),'dl-torrent-control-label'));
    const segment=e('div','','dl-torrent-view-toggle dl-segmented-toggle');
    segment.setAttribute('role','group');segment.setAttribute('aria-label',t('downloader_bridge', 'File view'));
    const slider=e('span','','dl-torrent-view-slider dl-segmented-slider');
    slider.setAttribute('aria-hidden','true');
    const treeButton=iconButton('tree',t('downloader_bridge', 'Tree view'));
    const flatButton=iconButton('list',t('downloader_bridge', 'Flat list'));
    treeButton.classList.add('dl-torrent-view-button','dl-segmented-button');
    flatButton.classList.add('dl-torrent-view-button','dl-segmented-button');
    segment.append(slider,treeButton,flatButton);
    const setView=mode=>{
      view=mode;segment.dataset.view=mode;
      treeButton.setAttribute('aria-pressed',String(mode==='tree'));
      flatButton.setAttribute('aria-pressed',String(mode==='flat'));
      draw();
    };
    treeButton.addEventListener('click',()=>setView('tree'));
    flatButton.addEventListener('click',()=>setView('flat'));
    viewControl.append(segment);

    // Desktop-style unified sort menu: one checked type, one checked direction.
    const sortControl=e('div','','dl-torrent-control dl-torrent-sort-control');
    const sortButton=iconButton('sort',t('downloader_bridge', 'Order by'));
    sortButton.setAttribute('aria-haspopup','menu');
    sortButton.setAttribute('aria-expanded','false');
    const sortMenu=e('div','','dl-torrent-sort-menu');
    sortMenu.setAttribute('role','menu');sortMenu.setAttribute('aria-label',t('downloader_bridge', 'Order by'));
    sortMenu.hidden=true;
    const sortOptions=[];
    const sortOption=(group,value,label)=>{
      const button=e('button','','dl-torrent-sort-option');
      button.type='button';button.setAttribute('role','menuitemradio');
      const tick=e('span','✓','dl-torrent-sort-check');tick.setAttribute('aria-hidden','true');
      button.append(tick,e('span',label));
      button.addEventListener('click',()=>{
        if(group==='type')order=value;else direction=value;
        updateSortMenu();closeSortMenu();draw();sortButton.focus();
      });
      sortOptions.push({button,group,value,tick});
      return button;
    };
    const divider=e('div','','dl-torrent-sort-divider');
    divider.setAttribute('role','separator');
    sortMenu.append(
      sortOption('type','name',t('downloader_bridge', 'Name')),
      sortOption('type','size',t('downloader_bridge', 'Size')),
      divider,
      sortOption('direction','asc',t('downloader_bridge', 'Ascending (A–Z)')),
      sortOption('direction','desc',t('downloader_bridge', 'Descending (Z–A)'))
    );
    const updateSortMenu=()=>{
      for(const {button,group,value,tick} of sortOptions){
        const checked=(group==='type'?order:direction)===value;
        button.setAttribute('aria-checked',String(checked));
        tick.hidden=!checked;
      }
      sortButton.title=t('downloader_bridge', 'Order by: {field}, {direction}', {
        field:order==='name'?t('downloader_bridge', 'Name'):t('downloader_bridge', 'Size'),
        direction:direction==='asc'?t('downloader_bridge', 'ascending'):t('downloader_bridge', 'descending'),
      });
    };
    const closeSortMenu=()=>{
      sortMenu.hidden=true;sortButton.setAttribute('aria-expanded','false');
    };
    sortButton.addEventListener('click',()=>{
      sortMenu.hidden=!sortMenu.hidden;
      sortButton.setAttribute('aria-expanded',String(!sortMenu.hidden));
      if(!sortMenu.hidden){
        const active=sortOptions.find(o=>o.group==='type' && o.value===order);
        active?.button.focus();
      }
    });
    dialog.addEventListener('click',event=>{
      if(!sortControl.contains(event.target))closeSortMenu();
    });
    dialog.addEventListener('keydown',event=>{
      if(event.key==='Escape' && !sortMenu.hidden){
        event.preventDefault();event.stopPropagation();
        closeSortMenu();sortButton.focus();
      }
    });
    updateSortMenu();
    sortControl.append(sortButton,sortMenu);
    controls.append(viewControl,sortControl);

    // Always-visible filters, laid out in the order they are used.
    const filterPanel=e('div','','dl-torrent-filter-panel');
    filterPanel.setAttribute('role','group');
    filterPanel.setAttribute('aria-label',t('downloader_bridge', 'Torrent file filters'));
    const typeGroup=e('fieldset','','dl-torrent-type-filter');
    typeGroup.append(e('legend',t('downloader_bridge', 'File type')));
    const typeOptions=e('div','','dl-torrent-type-options');
    for(const ext of availableExtensions){
      const label=e('label','','dl-torrent-type-option');
      const check=e('input');check.type='checkbox';check.checked=true;
      check.addEventListener('change',()=>{
        if(check.checked)extensions.add(ext);else extensions.delete(ext);
        draw();
      });
      label.append(check,e('span',ext?ext.slice(1):t('downloader_bridge', 'No extension')));
      typeOptions.append(label);
    }
    typeGroup.append(typeOptions);
    const sizeGroup=e('fieldset','','dl-torrent-size-filter');
    sizeGroup.append(e('legend',t('downloader_bridge', 'File size (MiB)')));
    const sizeBounds=e('div','','dl-torrent-size-bounds');
    const minimum=e('input','','dl-input');minimum.type='number';
    minimum.min='0';minimum.step='any';minimum.placeholder=t('downloader_bridge', 'Min');
    const maximum=e('input','','dl-input');maximum.type='number';
    maximum.min='0';maximum.step='any';maximum.placeholder=t('downloader_bridge', 'Max');
    const readBound=(input,fallback)=>{
      if(input.value.trim()==='')return fallback;
      const value=Number(input.value);
      return Number.isFinite(value) && value>=0 ? value*1024*1024 : fallback;
    };
    const updateBounds=()=>{
      minBytes=readBound(minimum,0);
      maxBytes=readBound(maximum,Infinity);
      draw();
    };
    minimum.addEventListener('input',updateBounds);
    maximum.addEventListener('input',updateBounds);
    sizeBounds.append(labeled(t('downloader_bridge', 'Minimum'),minimum),labeled(t('downloader_bridge', 'Maximum'),maximum));
    sizeGroup.append(sizeBounds);
    const nameGroup=e('fieldset','','dl-torrent-name-filter');
    nameGroup.append(e('legend',t('downloader_bridge', 'File name')));
    const query=e('input','','dl-input');query.type='search';
    query.placeholder=t('downloader_bridge', 'File name');query.setAttribute('aria-label',t('downloader_bridge', 'Filter by file name'));
    query.addEventListener('input',draw);
    nameGroup.append(query);
    const pathGroup=e('fieldset','','dl-torrent-path-filter');
    pathGroup.append(e('legend',t('downloader_bridge', 'Path name')));
    const pathQuery=e('input','','dl-input');pathQuery.type='search';
    pathQuery.placeholder=t('downloader_bridge', 'Path segment');
    pathQuery.setAttribute('aria-label',t('downloader_bridge', 'Filter by partial path segment'));
    pathQuery.addEventListener('input',draw);
    pathGroup.append(pathQuery);
    filterPanel.append(typeGroup,sizeGroup,nameGroup,pathGroup);
    const selectionLine=e('div','','dl-torrent-selection');
    const count=e('span','','dl-muted dl-picker-count');
    selectionLine.append(count);
    const files=e('div','','dl-torrent-files');
    picker.append(filterPanel,controls,selectionLine,files);

    const matching=()=>torrentMatches(manifestFiles,query.value,order,{
      extensions,minBytes,maxBytes,path:pathQuery.value,
    },direction);
    let folderChecks=[],fileChecks=[];
    function updateSelection(){
      for(const {check,index} of fileChecks)check.checked=selected.has(index);
      for(const {check,rows,scopeRows,totalRows,sizeOutput} of folderChecks){
        // Tri-state is deliberately based ONLY on visible rows, even for All files.
        const checked=rows.filter(row=>selected.has(row.index)).length;
        check.checked=rows.length>0 && checked===rows.length;
        check.indeterminate=checked>0 && checked<rows.length;
        check.disabled=scopeRows.length===0;
        sizeOutput.textContent=sizeLabel(torrentSelectedBytes(totalRows,selected));
      }
      count.textContent=t('downloader_bridge', '{selected} of {total} files selected · {size} total', {
        selected:localizedNumber(selected.size),total:localizedNumber(manifestFiles.length),size:sizeLabel(torrentSelectedBytes(manifestFiles,selected)),
      });
    }
    function applyScope(rows,checked){
      selected=chooseFiltered(selected,rows,checked);
      updateSelection();refreshSubmit();
    }
    function folderCheck(rows,name,scopeRows,totalRows,sizeOutput){
      const check=e('input');check.type='checkbox';
      check.setAttribute('aria-label',t('downloader_bridge', 'Select files in {name}', {name}));
      check.addEventListener('click',event=>event.stopPropagation());
      check.addEventListener('change',()=>applyScope(scopeRows,check.checked));
      folderChecks.push({check,rows,scopeRows,totalRows,sizeOutput});
      return check;
    }
    function fileLabel(item,showPath=false){
      const label=e('label','','dl-torrent-file');
      const check=e('input');check.type='checkbox';check.checked=selected.has(item.index);
      fileChecks.push({check,index:item.index});
      check.addEventListener('change',()=>{
        if(check.checked)selected.add(item.index);
        else selected.delete(item.index);
        updateSelection();refreshSubmit();
      });
      label.append(check,e('span',showPath?item.path:item.name,'dl-torrent-name'),
        e('small',sizeLabel(item.size_bytes),'dl-muted'));
      return label;
    }
    function descendants(node){
      const result=[...node.files];
      for(const child of node.folders.values())result.push(...descendants(child));
      return result;
    }
    function folderRow(name,visibleRows,allRows,scopeRows=visibleRows){
      const group=e('details','','dl-torrent-folder');
      group.open=true;
      const heading=e('summary');
      const expander=e('span','','dl-torrent-expander');
      expander.setAttribute('aria-hidden','true');
      const size=e('small','','dl-torrent-folder-size dl-muted');
      heading.append(expander,folderCheck(visibleRows,name,scopeRows,allRows,size),
        e('span',name,'dl-torrent-folder-name'),size);
      const children=e('div','','dl-torrent-children');
      group.append(heading,children);
      return {group,children};
    }
    function drawTree(node,fullNode,parent){
      const folders=[...node.folders.entries()].sort(([a,childA],[b,childB])=>{
        if(order==='size'){
          const bytes=node=>descendants(node).reduce((sum,file)=>sum+file.size_bytes,0);
          const delta=bytes(childA)-bytes(childB);
          if(delta)return direction==='desc'?-delta:delta;
        }
        return (direction==='desc'?-1:1)*compare(a,b);
      });
      for(const [name,child] of folders){
        const allRows=descendants(fullNode.folders.get(name));
        const {group,children}=folderRow(name,descendants(child),allRows);
        drawTree(child,fullNode.folders.get(name),children);
        parent.append(group);
      }
      for(const file of node.files)parent.append(fileLabel(file));
    }
    function draw(){
      files.replaceChildren();folderChecks=[];fileChecks=[];
      const matches=matching();
      const fullTree=torrentTree(manifestFiles);
      // The master checkbox acts on the current filter; totals retain hidden selections.
      const {group,children}=folderRow(t('downloader_bridge', 'All files'),matches,manifestFiles);
      group.classList.add('dl-torrent-all-files');
      if(!matches.length)children.append(e('p',t('downloader_bridge', 'No files match the current filter.'),'dl-muted'));
      else if(view==='tree')drawTree(torrentTree(matches),fullTree,children);
      else for(const file of matches)children.append(fileLabel(file,true));
      files.append(group);
      updateSelection();refreshSubmit();
    }
    setView('tree');
    return picker;
  }
  function showTorrentManifest(manifest) {
    manifestFiles=torrentRows(manifest);
    const remote=remoteTorrentSource(currentUrl);
    torrentDigest=remote?manifest?.torrent_metadata_sha256:undefined;
    if(remote&&!validGalleryIdentity(torrentDigest))throw new Error('Unverified torrent metadata');
    torrentSource=manifestFiles.length ? (remote?'remote':'magnet') : 'none';
    selected=new Set(manifestFiles.map(item=>item.index));
    details.replaceChildren();
    if(!manifestFiles.length)details.append(e('p',t('downloader_bridge', 'No selectable files were reported for this torrent.'),'dl-muted'));
    else details.append(torrentPicker());
    refreshSubmit();
  }

  async function render(next, result, failure='could_not_check') {
    kind=next;preview=result;details.replaceChildren();details.hidden=false;
    dialog.classList.toggle('dl-torrent-dialog',kind==='torrent');
    download.hidden=true;quality=null;audioOnly=null;subtitles=null;subtitleLanguage=null;
    container=null;cbz=null;pageChoice=null;filter=null;dateFrom=null;dateTo=null;dateFrame=null;bulkCheck=null;audioCollection=false;selected=new Set();
    playlistAutoSelect=true;limit=Infinity;torrentSource='none';torrentDigest=undefined;manifestFiles=[];
    message('');
    if(kind==='unsupported'){
      // Exactly one explanation, in the status line; no unsupported heading
      // or second diagnosis based on an extractor check that did not succeed.
      details.hidden=true;
      if(looksLikeDirectFile(currentUrl)){
        const tryDirect=e('button',t('downloader_bridge', 'Try as a direct file'));tryDirect.type='button';
        tryDirect.addEventListener('click',()=>{void render('direct',null);});
        details.append(tryDirect);
        details.hidden=false;
      }
      message(linkFailureMessage(failure));
      return;
    }
    if(kind==='manga-series'){
      const token=generation,source=currentUrl;
      details.append(e('h3',t('downloader_bridge', 'Manga / comics')+(result.title?' · '+result.title:'')));
      chapterPicker=createChapterPicker({api,initial:result,source,folder,isCurrent:()=>!closed&&token===generation&&source===currentUrl,onChange:refreshSubmit});
      details.append(chapterPicker.root);refreshSubmit();return;
    }
    if(kind==='telegram'||kind==='original'){
      details.append(e('h3',kind==='telegram'?t('downloader_bridge', 'Telegram post'):t('downloader_bridge', 'Original attachments')));
      if(kind==='original'&&preview.original_item_count>1)
        details.append(e('p',t('downloader_bridge', 'All {count} items in this post will be downloaded.',{count:localizedNumber(preview.original_item_count)})));
      details.append(e('p',t('downloader_bridge', 'Download the original attachment. Its type and size are checked when the download starts.'),'dl-muted'));
      refreshSubmit();return;
    }
    if(kind==='torrent'){
      const token=generation;
      if(!/^magnet:\?/i.test(currentUrl)&&!remoteTorrentSource(currentUrl)){
        message(t('downloader_bridge', 'Invalid torrent link.'));
        return;
      }
      details.append(e('p',t('downloader_bridge', 'Loading torrent file list…'),'dl-muted'));
      busy=true;refreshSubmit();
      try{
        const manifest=await api('/torrent-manifest','POST',{url:currentUrl});
        if(token!==generation||closed)return;
        showTorrentManifest(manifest);
        message('');
      }catch(error){
        if(token!==generation||closed)return;
        details.replaceChildren();
        message(remoteTorrentSource(currentUrl)?t('downloader_bridge', 'Could not verify the torrent file list.'):t('downloader_bridge', 'Could not load the torrent file list. Check the magnet link.'));
      }finally{busy=false;refreshSubmit();}
      return;
    }
    if(kind==='direct'){
      const token=generation, inspectedUrl=currentUrl;
      let metadata=null;
      headBusy=true;refreshSubmit();
      try{
        // This is a signed Core HEAD inspection only; the browser never
        // contacts the source or reads downloaded content directly.
        metadata=await api('/direct-metadata','POST',{url:inspectedUrl});
      }catch{
        // Unsupported HEAD, redirects or blocked targets must not be
        // presented as verified file metadata.
      }finally{
        if(token===generation)headBusy=false;
      }
      if(token!==generation||closed||currentUrl!==inspectedUrl)return;
      // A filename-looking URL may still point to an ordinary HTML page.
      // Do not offer a download if HEAD actually identifies web content.
      if(['text/html','application/xhtml+xml'].includes(metadata?.mime)){
        kind='unsupported';
        details.append(e('h3',t('downloader_bridge', 'Not a direct file')));
        message(t('downloader_bridge', 'This address returns a web page, not a downloadable file.'));
        refreshSubmit();
        return;
      }
      let filename=t('downloader_bridge', 'Unknown filename'), fileType=t('downloader_bridge', 'Unverified direct file'), bytes=null;
      try {const segment=new URL(inspectedUrl).pathname.split('/').pop();if(segment)filename=decodeURIComponent(segment);}
      catch { /* filename remains unknown */ }
      if(typeof metadata?.filename==='string' && metadata.filename)filename=metadata.filename;
      if(typeof metadata?.mime==='string' && metadata.mime)fileType=metadata.mime;
      if(Number.isSafeInteger(metadata?.size) && metadata.size>=0)bytes=metadata.size;
      details.append(e('h3',t('downloader_bridge', 'Direct file')));
      const thumbnailUrl=directImageThumbnail(inspectedUrl,metadata?.mime);
      if(thumbnailUrl){
        const img=e('img','','dl-direct-thumbnail');
        img.src=thumbnailUrl;img.alt=filename;img.loading='lazy';
        img.addEventListener('error',()=>img.remove(),{once:true});
        details.append(img);
      }
      details.append(e('p',t('downloader_bridge', 'Name: {filename}', {filename})),
        e('p',t('downloader_bridge', 'Type: {fileType}', {fileType})),e('p',t('downloader_bridge', 'Size: {size}', {size:sizeLabel(bytes)})),
        e('p',t('downloader_bridge', 'No quality or conversion controls apply.'),'dl-muted'));
      message(metadata && (metadata.filename||metadata.mime||bytes!==null)?'':
        t('downloader_bridge', 'We have not confirmed this file\'s type or size. Review the filename before downloading.'));
      refreshSubmit();return;
    }
    const prefs=await settings;
    if(closed || currentUrl!==url.value.trim())return;
    const headingText={
      video:t('downloader_bridge', 'Video'),audio:t('downloader_bridge', 'Audio / music'),playlist:t('downloader_bridge', 'Playlist'),
      channel:t('downloader_bridge', 'Channel / series'),gallery:t('downloader_bridge', 'Image gallery / album'),manga:t('downloader_bridge', 'Manga / comics'),
    }[kind]||t('downloader_bridge', 'Media');
    const title=e('h3',(manifestPreview(preview)?t('downloader_bridge', 'Stream manifest'):headingText)+(preview?.title?' · '+preview.title:''));
    details.append(title);
    if(kind==='video' && (preview?.live_status==='is_live'||preview?.is_live===true))
      title.append(e('span',t('downloader_bridge', 'Live'),'dl-live-badge'));
    let advanced;
    if(identityGallery()){
      advanced=e('details','','dl-options');
      advanced.append(e('summary',t('downloader_bridge', 'Advanced')));
      details.append(advanced);
    }else if(kind==='video' && manifestPreview(preview)){
      const media=mediaControls(prefs,false,false,true);
      // The pinned native engine muxes without transcoding. Do not promise
      // WebM, audio-only conversion, or subtitles in this public-only slice.
      container=pick([['original',t('downloader_bridge', 'Automatic format (no conversion)')],
        ['mp4','MP4'],['mkv','MKV'],['ts','MPEG-TS']], 'original');
      container.setAttribute('aria-label',t('downloader_bridge', 'Format'));
      media.append(labeled(t('downloader_bridge', 'Format'),container));
      details.append(media,e('p',t('downloader_bridge', 'The stream is checked when the download starts.'),'dl-muted'));
    }else if(kind==='video' && recordingPreview(preview)){
      // Live recording supports only its original stream and exact quality.
      // Do not display subtitle, audio conversion or container promises.
      details.append(mediaControls(prefs,false,false,true));
    }else if(kind==='playlist' && bbdownPlaylistPreview(preview)){
      // Only automatic quality is exposed until owner-specific membership
      // requirements can be determined without guessing from the URL.
    }else if(kind==='audio'||(['playlist','channel'].includes(kind)&&audioPlaylistPreview(preview))){
      audioCollection=kind!=='audio';
      const media=mediaControls(prefs,true,false);
      advanced=advancedVideo([],true);
      details.append(media,advanced);
    }else{
      const media=mediaControls(prefs,false,true);
      advanced=advancedVideo(preview?.subtitle_languages||[],false);
      details.append(media,advanced);
    }
    if(['playlist','channel','gallery','manga'].includes(kind)){
      const page=appendPreviewPage([],preview,0);
      choices=page.rows;
      previewNextOffset=page.nextOffset;
      if(kind==='playlist'){
        for(const row of choices)selected.add(row.index);
      }else{
        details.append(e('p',(['channel','gallery'].includes(kind)?t('downloader_bridge','Loaded items with known dates appear newest first. Other items keep source order; more can be loaded.'):t('downloader_bridge', 'Items appear in the order received. Some previews may not include dates or pictures; more items can be loaded.')),'dl-muted'));
      }
      details.append(itemPicker(kind,advanced));
    }
    refreshSubmit();
  }
  async function detect(input) {
    const token=++generation;
    const value=input.trim();currentUrl=value;observation?.disconnect();chapterPicker?.dispose();chapterPicker=null;batchIds.clear();
    details.hidden=true;download.hidden=true;download.disabled=true;kind='unsupported';
    dialog.classList.remove('dl-torrent-dialog');
    details.replaceChildren();preview=null;previewNextOffset=null;choices=[];selected=new Set();
    message('');
    const magnet=/^magnet:\?/i.test(value);
    if(!isValidSourceLink(value)){
      spinner.hidden=true;
      message(value?linkFailureMessage(classifyLinkFailure(value)):'');
      return;
    }
    spinner.hidden=false;
    if(magnet || (()=>{try{return TORRENT.test(new URL(value).pathname)}catch{return false}})()){
      await render('torrent',null);if(token===generation&&!closed)spinner.hidden=true;return;
    }
    let telegramRequired=false;
    if(isTelegramSource(value)){
      // Only a positive signed eligibility response admits this candidate.
      // A missing connection is not a reason to suppress another active
      // extractor: retain the hint until ordinary detection is exhausted.
      try{
        const eligibility=await api('/telegram/connection/eligibility','POST',{url:value});
        if(token!==generation||closed)return;
        telegramRequired=eligibility?.required===true;
        if(eligibility?.required===false){
          spinner.hidden=true;
          await render('telegram',null);return;
        }
      }catch{
        if(token!==generation||closed)return;
        // No affirmative requirement evidence. Continue ordinary detection.
      }
    }
    if(looksLikeDirectFile(value)){
      await render('direct',null);
      if(token===generation&&!closed)spinner.hidden=true;
      return;
    }
    if(isRawManifestLink(value)){
      try {
        const inventory=await api('/engines');
        if(token!==generation||closed)return;
        if(rawManifestAvailable(inventory)){
          // A positive remedy is based on this owner's actual previous
          // authentication failure. Unknown/old Core remains compatible.
          let remedy=null;
          try { remedy=await api('/cookie-remedy','POST',{url:value,engine:'n-m3u8dl-re'}); }
          catch { /* no evidence; keep the existing detection path */ }
          if(token!==generation||closed)return;
          spinner.hidden=true;
          if(remedy?.required===true){
            showCookieRequirement(value);
            return;
          }
          await render('video',{kind:'video',manifest_engine:'n-m3u8dl-re'});
          return;
        }
      } catch {
        if(token!==generation||closed)return;
        // An older or temporarily unavailable Core keeps the prior preview path.
      }
    }
    let original=null, detected='unsupported', failure='could_not_check';
    try{
      original=await api('/media-preview','POST',{url:value,max_entries:PAGE,offset:0,allow_original_fallback:true});
      if(token!==generation||closed)return;
      if(bbdownPlaylistPreview(original)){
        try {
          const inventory=await api('/engines');
          if(token!==generation||closed)return;
          if(!bbdownAvailable(inventory))original={...original,bbdown_engine:null};
        }catch{
          if(token!==generation||closed)return;
          original={...original,bbdown_engine:null};
        }
      }
      detected=classifyPreview(value,original);
      if(detected==='video'&&recordingPreview(original)){
        // A live preview alone does not establish that the selected recording
        // engine can authenticate. Reuse its exact prior failure evidence.
        let remedy=null;
        try { remedy=await api('/cookie-remedy','POST',{url:value,engine:'streamlink'}); }
        catch { /* older or unavailable Core does not provide evidence */ }
        if(token!==generation||closed)return;
        if(remedy?.required===true){
          spinner.hidden=true;
          showCookieRequirement(value);
          return;
        }
      }
    }catch(error){
      if(token!==generation||closed)return;
      failure=classifyLinkFailure(value,error);
    }
    // Do not disturb a successful video/audio/list extractor. Only an
    // unsupported or unconfirmed direct guess gets the public gallery probe.
    if((detected==='unsupported'||detected==='direct'||detected==='original'||detected==='manga')&&failure!=='malformed'&&failure!=='item_not_found'){
      try{
        const gallery=await api('/media-preview','POST',{url:value,max_entries:PAGE,offset:0,engine:'gallery-dl'});
        if(token!==generation||closed)return;
        if(galleryPreviewIsSelectable(gallery)&&gallery.offset===0&&(detected!=='manga'||gallery.chapter_cbz===true)){
          original=gallery;detected=classifyPreview(value,gallery);
        }
      }catch{ /* preserve the original diagnosis; older Core is compatible */ }
    }
    if(token!==generation||closed)return;
    if(isMangaTitle(value)&&['unsupported','manga'].includes(detected)&&!['malformed','item_not_found'].includes(failure)){
      try{
        const directory=await api('/media-preview','POST',{url:value,max_entries:PAGE,offset:0,engine:'gallery-dl',allow_chapter_listing:true});
        if(token!==generation||closed)return;
        directoryPage(directory,0);original=directory;detected='manga-series';
      }catch{/* An old or unavailable Core retains the original diagnosis. */}
    }
    if(token!==generation||closed)return;
    // Do not override a successful media/gallery/direct preview, nor a
    // definite deleted/nonmedia result. Only the unresolved path can use
    // an exact previous typed authentication failure as additional evidence.
    if(detected==='unsupported'&&telegramRequired){
      spinner.hidden=true;
      showTelegramRequirement(value);
      return;
    }
    if(detected==='unsupported'&&failure==='cookie_auth_required'){
      spinner.hidden=true;
      showCookieRequirement(value);
      return;
    }
    if(detected==='unsupported'&&failure==='could_not_check'){
      let remedy=null;
      try { remedy=await api('/cookie-remedy','POST',{url:value,engine:'yt-dlp'}); }
      catch { /* an unrecognized or older server gives no positive hint */ }
      if(token!==generation||closed)return;
      if(remedy?.required===true){
        spinner.hidden=true;
        showCookieRequirement(value);
        return;
      }
    }
    spinner.hidden=true;
    await render(detected,original,failure);
  }
  function schedule(){
    buttons.hidden=!linkActionsVisible([url.value]);
    clearTimeout(timer);++generation;chapterPicker?.dispose();chapterPicker=null;headBusy=false;spinner.hidden=true;details.hidden=true;download.hidden=true;
    kind='unsupported';download.disabled=true;message('');
    timer=setTimeout(()=>{void detect(url.value);},220);
  }
  url.addEventListener('input',schedule);
  // Pasted Talk links must start detection without a second confirmation.
  if(suggested.trim())void detect(suggested);
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    // A hidden submit button can still be the form's default on Enter.
    // Never submit stale detection results when the link has changed.
    if(details.hidden||currentUrl!==url.value.trim()||!available()||download.disabled)return;
    if(kind==='manga-series'){
      if(typeof globalThis.crypto?.randomUUID!=='function'){notify(t('downloader_bridge', 'A secure browser connection is required to start downloads.'));return;}
      const picker=chapterPicker,token=generation;let completed=0;
      busy=true;url.disabled=true;picker.lock(true);refreshSubmit();
      try{
        const jobs=await picker.resolveJobs();
        for(const job of jobs){
          if(closed||token!==generation)break;
          const identity=JSON.stringify(job.body);
          if(!batchIds.has(identity))batchIds.set(identity,globalThis.crypto.randomUUID());
          const created=await api('/jobs','POST',{...job.body,submission_id:batchIds.get(identity)});
          if(!created?.id)throw Error('Missing queued job confirmation');
          completed++;picker.confirm(job.source);queued(created);
        }
        if(!closed&&token===generation){notify(t('downloader_bridge', 'Queued {count} chapters.',{count:localizedNumber(completed)}));dialog.close();}
      }catch{
        if(!closed)notify(t('downloader_bridge', 'Queued {count} chapters. Remaining selections were kept; check the link and try again.',{count:localizedNumber(completed)}));
      }finally{busy=false;url.disabled=false;if(!closed&&token===generation){picker.lock(false);refreshSubmit();}}
      return;
    }
    const target=currentUrl;
    const audio=kind==='audio'||audioCollection||Boolean(audioOnly?.checked);
    let body;
    try{
      body=filesJobRequest(target,folder,quality?.value||'best',audio,{
        kind,container:container?.value||'original',
        ...(kind==='video'&&recordingPreview(preview)?{recordingEngine:'streamlink'}:{}),
        ...(kind==='video'&&manifestPreview(preview)?{manifestEngine:'n-m3u8dl-re'}:{}),
        ...(kind==='playlist'&&bbdownPlaylistPreview(preview)?{bbdownEngine:'bbdown'}:{}),
        subtitles:Boolean(subtitles?.checked),subtitleLanguage:subtitleLanguage?.value||
          (navigator.language||'en').split('-')[0].toLowerCase(),
        selectedIndices:[...selected],cbz:cbz?.checked,
        ...(torrentSource==='remote'?{torrentMetadataSha256:torrentDigest}:{}),
        ...(wholePlaylistSelected()?{wholePlaylist:true}:{}),
        ...(identityGallery()?{extractor:'gallery-dl',chapterCbz:preview.chapter_cbz===true,galleryItemIds:selectedGalleryIdentities(choices,selected)}:{}),
      });
    }catch(error){notify(t('downloader_bridge', 'Please review your download options and try again.'));return;}
    // Retry one unchanged action with the same key. New user choices
    // intentionally begin a new Core submission. The identity is never logged.
    const identity=JSON.stringify(body);
    if(identity!==lastSubmissionPayload){
      if(typeof globalThis.crypto?.randomUUID!=='function'){
        notify(t('downloader_bridge', 'A secure browser connection is required to start downloads.'));
        return;
      }
      lastSubmissionPayload=identity;
      lastSubmissionId=globalThis.crypto.randomUUID();
    }
    body.submission_id=lastSubmissionId;
    busy=true;refreshSubmit();
    try{
      const created=await api('/jobs','POST',body);
      if (!created || !created.id) throw new Error('Missing queued job confirmation');
      notify(DOWNLOAD_QUEUED_MESSAGE);
      queued(created);dialog.close();
    }catch(error){
      const reason=error instanceof Error?error.message:'';
      if(/app.password|files.connection|credentials.unavailable|not.connected/i.test(reason)){
        filesConnection='missing';
        explainFilesConnection(t('downloader_bridge', 'Your Nextcloud Files connection needs attention. Reconnect in Downloader settings.'));
        notify(t('downloader_bridge', 'Connect Files in Downloader settings before retrying.'));
      }else if(/destination.folder|cannot.open.destination|not.writable/i.test(reason)){
        notify(t('downloader_bridge', 'The destination folder is unavailable. Choose a folder in Downloader settings and retry.'));
      }else if(/401|403|not.authorized|unauthorized/i.test(reason)){
        notify(t('downloader_bridge', 'Downloader is not available for this account. Ask your Nextcloud administrator.'));
      }else{
        notify(t('downloader_bridge', 'Could not start the download. Please try again. Your link and selections were kept.'));
      }
    }
    finally{busy=false;refreshSubmit();}
  });
  return dialog;
}
