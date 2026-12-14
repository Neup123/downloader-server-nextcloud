import { contentCategoryFor, SUPPORTED_SOURCE_KINDS } from './content-routes.mjs';

/**
 * One signed Nextcloud submission. The content class comes from Core's
 * extractor preview, not a named preset or a browser-selected engine.
 */
export function selectedMediaFormat(quality = 'best', audioOnly = false, container = 'original') {
  const audio = audioOnly;
  if (audio) {
    const filter = quality === '192' ? '[abr<=192]' : quality === '128' ? '[abr<=128]' : '';
    const base = quality === 'small' ? 'worstaudio' : 'bestaudio' + filter;
    if (container === 'original') return base;
    if (!['m4a','webm'].includes(container)) throw new Error('Unsupported audio container.');
    const ext = container === 'm4a' ? 'm4a' : 'webm';
    return 'bestaudio' + filter + '[ext=' + ext + ']/' + base;
  }
  const height = ({'best':null,'1080':1080,'720':720,'480':480})[quality];
  if (height === undefined) throw new Error('Unsupported video quality.');
  const limit = height === null ? '' : '[height<=' + height + ']';
  const base = height === null ? null : 'bestvideo' + limit + '+bestaudio/best' + limit;
  if (container === 'original') return base;
  if (!['mp4','webm'].includes(container)) throw new Error('Unsupported video container.');
  const audioExt = container === 'mp4' ? 'm4a' : 'webm';
  return 'bestvideo' + limit + '[ext=' + container + ']+bestaudio[ext=' +
    audioExt + ']/best' + limit + '[ext=' + container + ']/' + (base || 'bv*+ba/b');
}

export function playlistIndices(indices,{maxIndex=100100,maxLength=14000}={}) {
  if (!Array.isArray(indices) || !indices.length || indices.length > maxIndex ||
      indices.some(index => !Number.isInteger(index) || index < 1 || index > maxIndex)) {
    throw new Error('Select at least one listed item.');
  }
  const ordered=[...new Set(indices)].sort((a,b)=>a-b);
  // Keep old small-list formatting stable. Large collections must not exceed
  // the signed gateway's 16k options limit when "all" was selected.
  const explicit=ordered.length<=100?ordered.join(','):null;
  if(explicit!==null&&explicit.length<=maxLength)return explicit;
  const ranges=[];
  for(let i=0;i<ordered.length;){
    let j=i;while(j+1<ordered.length && ordered[j+1]===ordered[j]+1)j++;
    ranges.push(j>i ? ordered[i]+'-'+ordered[j] : String(ordered[i]));
    i=j+1;
  }
  const expression=ranges.join(',');
  if(expression.length>maxLength)throw new Error('Select fewer separate items.');
  return expression;
}

// The pinned Core yt-dlp/BBDown adapters accept at most four-digit indices
// and a 512-character expression. Torrent indices use their distinct limit.
export const mediaPlaylistIndices=indices=>playlistIndices(indices,{maxIndex:9999,maxLength:512});

export const torrentFileIndices=indices=>playlistIndices(indices,{maxIndex:1048576,maxLength:1024});
export function remoteTorrentSource(value) {
  try {
    const url=new URL(value);
    return ['http:','https:'].includes(url.protocol)&&!url.username&&!url.password&&!url.hash&&url.pathname.toLowerCase().endsWith('.torrent');
  }catch{return false;}
}
export const MAX_GALLERY_SELECTION=200;
export function validGalleryIdentity(value) {
  return typeof value==='string' && /^[a-f0-9]{64}$/.test(value);
}
export function galleryIdentityList(values) {
  if(!Array.isArray(values)||!values.length||values.length>MAX_GALLERY_SELECTION||
     values.some(value=>!validGalleryIdentity(value))||new Set(values).size!==values.length)
    throw new Error('Invalid gallery file selection.');
  return [...values].sort();
}
/** Routing hint only: Core validates the complete channel-post URL. */
export function isTelegramSource(url) {
  try {
    const source=new URL(url);
    return source.protocol==='https:' && !source.username && !source.password
      && ['t.me','www.t.me','telegram.me','www.telegram.me'].includes(source.hostname)
      && (!source.port || source.port==='443');
  } catch {return false;}
}
function attachSubmissionIdentity(payload,id) {
  if(id===undefined)return;
  if(typeof id!=='string'||!/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(id))
    throw new Error('Invalid download retry identity.');
  payload.submission_id=id;
}
export function filesJobRequest(url, folder, quality = 'best', audioOnly = false, options = {}) {
  const audioChoices = ['best', '192', '128', 'small'];
  const videoChoices = ['best', '1080', '720', '480'];
  if (!(audioOnly ? audioChoices : videoChoices).includes(quality)) {
    throw new Error('Unsupported audio/video quality.');
  }
  const kind = options.kind || 'auto';
  if(kind==='telegram'||kind==='original'){
    // Original attachments have no proven media type or selectable formats.
    // The existing worker independently admits its default yt-dlp fallback.
    if((kind==='telegram'&&!isTelegramSource(url))||audioOnly||quality!=='best'||options.subtitles===true
        ||options.extractor||options.recordingEngine||options.manifestEngine||options.bbdownEngine
        ||(options.container&&options.container!=='original')||options.selectedIndices?.length)
      throw new Error('Invalid original attachment selection.');
    const payload={url,engine:kind==='telegram'?'telegram':'yt-dlp'};
    if(folder!==null)payload.folder=folder;
    attachSubmissionIdentity(payload,options.submissionId);
    return payload;
  }
  if (!SUPPORTED_SOURCE_KINDS.includes(kind)) {
    throw new Error('Unsupported content type.');
  }
  const chapter = kind === 'manga' && options.extractor === 'gallery-dl' && options.chapterCbz === true;
  if (kind === 'manga' && !chapter && options.cbz !== false) {
    throw new Error('The extractor does not provide a CBZ packaging capability.');
  }
  if(kind==='torrent') {
    const remote=remoteTorrentSource(url);
    if(remote?!validGalleryIdentity(options.torrentMetadataSha256):(!/^magnet:\?/i.test(url)||options.torrentMetadataSha256!==undefined))
      throw new Error('Torrent download requires a magnet link or verified torrent metadata.');
  }
  if(options.extractor==='gallery-dl'){
    if((kind!=='gallery'&&!chapter)||audioOnly||(chapter&&typeof options.cbz!=='boolean'))
      throw new Error('Invalid image gallery selection.');
    const result={url,engine:'gallery-dl',content_type:contentCategoryFor(kind,false),
      overrides:{gallery_item_ids:galleryIdentityList(options.galleryItemIds)}};
    if(chapter&&options.cbz)result.overrides.gallery_pack_cbz=true;
    if(folder!==null)result.folder=folder;
    attachSubmissionIdentity(result,options.submissionId);
    return result;
  }
  if(options.bbdownEngine==='bbdown'){
    let parsed;
    try { parsed=new URL(url); } catch { throw new Error('Invalid Bilibili link.'); }
    const host=parsed.hostname.toLowerCase().replace(/\.$/,'');
    if(kind!=='playlist'||audioOnly||quality!=='best'||options.subtitles===true||
       options.recordingEngine||options.manifestEngine||
       (options.container && options.container!=='original')||
       !['http:','https:'].includes(parsed.protocol)||parsed.username||parsed.password||
       !(host==='bilibili.com'||host.endsWith('.bilibili.com'))||
       !/^\/video\/BV[A-Za-z0-9]+\/?$/.test(parsed.pathname))
      throw new Error('Invalid Bilibili playlist selection.');
    const indices=options.selectedIndices;
    if(!Array.isArray(indices)||indices.some(index=>!Number.isInteger(index)||index<1||index>9999))
      throw new Error('Invalid Bilibili part selection.');
    if(options.wholePlaylist===true)throw new Error('BBDown requires explicit selected parts.');
    const pages=mediaPlaylistIndices(indices);
    const result={url,engine:'bbdown',content_type:'video',overrides:{quality:'best',pages}};
    if(folder!==null)result.folder=folder;
    attachSubmissionIdentity(result,options.submissionId);
    return result;
  }
  const media = !['auto','direct','torrent'].includes(kind);
  const container = options.container || 'original';
  const recording = options.recordingEngine === 'streamlink';
  const manifest = options.manifestEngine === 'n-m3u8dl-re';
  if(manifest && (recording || kind!=='video' || audioOnly || options.subtitles===true || !['original','mp4','mkv','ts'].includes(container)))
    throw new Error('Unsupported stream manifest options.');
  if(recording && (kind!=='video' || audioOnly || container!=='original' || options.subtitles===true))
    throw new Error('Unsupported live recording options.');
  const format = recording || manifest || ['direct','torrent'].includes(kind) ? null : selectedMediaFormat(quality, audioOnly, container);
  const engine = manifest ? 'n-m3u8dl-re' : recording ? 'streamlink' : kind === 'torrent' ? 'aria2c' : kind === 'direct' ? 'generic' : media || format ? 'yt-dlp' : 'auto';
  const category = contentCategoryFor(kind, audioOnly);
  const payload = {url, engine, content_type: category};
  attachSubmissionIdentity(payload,options.submissionId);
  if (folder !== null) payload.folder = folder;
  const overrides = {};
  if(recording || manifest) overrides.quality = quality==='best'?'best':quality+'p';
  if(manifest) overrides.container=container;
  if (format !== null) {
    overrides.format = format;
    payload.audio_only = Boolean(audioOnly);
    payload.quality = quality;
  }
  if (media && options.subtitles === true && !audioOnly) {
    const language = options.subtitleLanguage;
    if (typeof language !== 'string' || !/^[a-zA-Z]{2,8}(?:-[a-zA-Z]{2,8})?$/.test(language)) {
      throw new Error('Invalid subtitle language.');
    }
    overrides.write_subtitles = true;
    overrides.subtitles_lang = language;
  }
  if (['playlist','channel','gallery','manga'].includes(kind)) {
    overrides.allow_playlist = true;
    if(options.wholePlaylist===true){
      if(kind!=='playlist'||!Array.isArray(options.selectedIndices)||!options.selectedIndices.length)
        throw new Error('Invalid full playlist selection.');
      // Override any server default filter explicitly.
      overrides.playlist_items='';
    }else overrides.playlist_items = mediaPlaylistIndices(options.selectedIndices);
  }
  if(kind==='torrent') {
    overrides.options = {'select-file': torrentFileIndices(options.selectedIndices)};
    if(remoteTorrentSource(url))overrides.torrent_metadata_sha256=options.torrentMetadataSha256;
  }
  if (Object.keys(overrides).length) payload.overrides = overrides;
  return payload;
}
