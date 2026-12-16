import {isKnownJobState, isTerminalJobState} from './job-states.generated.mjs';

/**
 * Shared presentation-only helpers for the Nextcloud header, Dashboard and
 * Files bridge. They never fetch, download, or handle API/WebDAV credentials.
 * @typedef {{id:string,url:string,status:string,engine?:string,owner_id?:string,output_engine?:string|null,
 * error?:string|null,progress?:{percent?:number,speed_bytes_per_second?:number,downloaded_bytes?:number,phase?:string,service?:string},
 * output_files?:Array<{filename:string,path?:string,verified?:boolean,file_id?:string|number,size_bytes?:number}>}} Job
 */

/**
 * Nextcloud's globally supplied t() is used for registered app translations.
 * Fallback preserves the English baseline in Node and pre-initialization.
 * Keep calls with literal strings so Nextcloud's extraction tool can find them.
 */
export function t(app, source, replacements = {}) {
  const nextcloud = globalThis.t;
  if (typeof nextcloud === 'function') return nextcloud(app, source, replacements);
  return source.replace(/\{(\w+)\}/g, (_, name) => String(replacements[name] ?? '{' + name + '}'));
}

/** A successful POST only acknowledges the queue, never verified delivery. */
export const DOWNLOAD_QUEUED_MESSAGE =
  t('downloader_bridge', 'Download queued. Follow progress in Downloads.');

/** @param {Job} job */
export function downloadTitle(job) {
  const output = job.output_files?.[0]?.filename;
  if (output) return output;
  try {
    const url = new URL(job.url);
    const last = decodeURIComponent(url.pathname.split('/').filter(Boolean).at(-1) || '');
    return last || url.hostname || t('downloader_bridge', 'Download');
  } catch {
    return t('downloader_bridge', 'Download');
  }
}

/** Use Nextcloud's regional locale, independently of its translation language. */
export function regionalLocale(formatter) {
  const host = globalThis.OC?.getLocale?.();
  const locale = typeof host === 'string' ? host.replaceAll('_', '-') : 'en-US';
  try {
    return formatter.supportedLocalesOf(locale).length ? locale : 'en-US';
  } catch {
    return 'en-US';
  }
}

/** Construct once per sort, not once per comparison of potentially large manifests. */
export function regionalCollator() {
  return new Intl.Collator(regionalLocale(Intl.Collator));
}

function numberFormatter(options) {
  return new Intl.NumberFormat(regionalLocale(Intl.NumberFormat), options);
}

export function localizedNumber(value, digits = 0, group = true) {
  return numberFormatter({minimumFractionDigits:digits, maximumFractionDigits:digits, useGrouping:group}).format(value);
}

export function localizedPercent(value) {
  return numberFormatter({style:'percent', maximumFractionDigits:0}).format(Math.max(0, Math.min(100, value))/100);
}

/**
 * Format timestamps using Nextcloud's regional locale, not the browser's
 * default locale (which can differ from the user's Nextcloud preference).
 * Invalid or missing timestamps return an empty string for caller fallback.
 */
export function localizedDateTime(value) {
  if (value === null || value === undefined || value === '') return '';
  const date = value instanceof Date ? value : new Date(value);
  if (!Number.isFinite(date.getTime())) return '';
  return date.toLocaleString(regionalLocale(Intl.DateTimeFormat));
}

/**
 * Both existing surfaces use binary scaling; keep their historical units and
 * precision policies explicit. Picker KiB/MiB are IEC symbols, not SI KB/MB.
 * Translate complete unit labels and never change byte values or filter inputs.
 */
function byteAmount(value, picker) {
  if (value < 1024) return t('downloader_bridge', '{size} B', {size:localizedNumber(value)});
  if (picker) {
    return value < 1024 ** 2
      ? t('downloader_bridge', '{size} KiB', {size:localizedNumber(value/1024, 1)})
      : t('downloader_bridge', '{size} MiB', {size:localizedNumber(value/1024**2, 1)});
  }
  let scaled=value, unit=0;
  do { scaled/=1024; unit++; } while (scaled>=1024 && unit<4);
  const size=localizedNumber(scaled, scaled<10 ? 1 : 0);
  switch(unit) {
    case 1:return t('downloader_bridge', '{size} KB', {size});
    case 2:return t('downloader_bridge', '{size} MB', {size});
    case 3:return t('downloader_bridge', '{size} GB', {size});
    default:return t('downloader_bridge', '{size} TB', {size});
  }
}

/** Core JobCard-compatible byte display. */
export function downloadAmount(input) {
  const n = input == null ? NaN : Number(input);
  return Number.isFinite(n) && n>=0 ? byteAmount(n, false) : '—';
}

/** Picker accepts only validated exact integer byte counts. */
export function pickerAmount(value) {
  return Number.isSafeInteger(value) && value>=0
    ? byteAmount(value, true) : t('downloader_bridge', 'Size not available');
}

/** Match the Core Download / Library JobCard content-type icon. */
export function downloadSymbol(job) {
  if (job.engine === 'gallery-dl' || job.engine === 'get-sauce') return '▧';
  if (/\.(mp3|ogg|wav|flac)(?:$|\?)/i.test(job.url)) return '♫';
  if (/\.(mp4|mkv|webm)(?:$|\?)/i.test(job.url) || job.engine === 'yt-dlp' || job.engine === 'streamlink') return '▶';
  return '↓';
}

export const SKIPPED_DETAIL = 'Download skipped: a file already exists in Nextcloud Files. The existing file was kept.';

/** Only recognize supported alternate producers; missing fields from older Core
 * and malformed or unchanged values do not change the existing history text.
 * @param {Job} job
 */
export function downloadProducerLabel(job) {
  const producer = job.output_engine;
  if (!['cobalt', 'you-get', 'yt-dlp'].includes(producer) || producer === job.engine) return null;
  return t('downloader_bridge', 'Downloaded with {engine}', {engine:producer});
}

/** @param {Job} job */
export function downloadHistoryStatus(job) {
  const producer = downloadProducerLabel(job);
  return [downloadStatus(job), producer].filter(Boolean).join(' · ');
}

/** @param {Job} job */
export function downloadStatusDetail(job) {
  const base = job.status === 'skipped'
    ? t('downloader_bridge', 'Download skipped: a file already exists in Nextcloud Files. The existing file was kept.')
    : downloadStatus(job);
  return [base, downloadProducerLabel(job)].filter(Boolean).join(' · ');
}

export function recordingCanStop(job) {
  return job.engine === 'streamlink' && job.can_stop === true && job.stop_requested !== true;
}

export function recordingStopLabel() {
  return t('downloader_bridge', 'Stop recording');
}

/**
 * Translate the complete progress message so the locale controls word order
 * and rate notation. This only formats reported values; it never changes the
 * job state. The header bubble already displays its percentage separately.
 * @param {Job} job
 */
function downloadingLabel(job, showPercentage) {
  const percentage = job.progress?.percent;
  const percent = showPercentage && Number.isFinite(percentage)
    ? localizedPercent(percentage) : null;
  const rate = Number(job.progress?.speed_bytes_per_second);
  const speed = Number.isFinite(rate) && rate > 0 ? downloadAmount(rate) : null;
  if (percent !== null && speed !== null) return t('downloader_bridge', 'Downloading {percent} · {speed}/s', {percent, speed});
  if (percent !== null) return t('downloader_bridge', 'Downloading {percent}', {percent});
  if (speed !== null) return t('downloader_bridge', 'Downloading · {speed}/s', {speed});
  return t('downloader_bridge', 'Downloading');
}

/** Lifecycle is supplementary to Core's canonical job state. Never allow
 * stale phase metadata to mask completion, failure, pause or delivery. */
function servicePhaseLabel(job) {
  if (!isKnownJobState(job.status) || isTerminalJobState(job.status)
      || !['starting', 'downloading', 'extracting'].includes(job.status)) return null;
  const service = job.progress?.service === 'pyload' ? 'pyLoad'
    : job.progress?.service === 'cobalt' ? 'cobalt' : null;
  if (!service) return null;
  switch (job.progress?.phase) {
    case 'starting_service': return t('downloader_bridge', 'Starting {service} service…', {service});
    case 'stopping_service': return t('downloader_bridge', 'Stopping {service} service…', {service});
    default: return null;
  }
}

/** Core's deadline is Unix seconds, independent of the browser display locale. */
export function verificationSeconds(job, now=Date.now()) {
  const deadline=job.progress?.verification_expires_at;
  return typeof deadline==='number' && Number.isFinite(deadline)
    ? Math.max(0,Math.ceil(deadline-now/1000)) : null;
}

export function verificationTimeLabel(seconds) {
  if(seconds===null)return t('downloader_bridge', 'Time remaining unavailable');
  if(seconds===0)return t('downloader_bridge', 'Verification time expired');
  return t('downloader_bridge', '{count} seconds remaining', {count:localizedNumber(seconds)});
}

/** @param {Job} job */
export function downloadStatus(job) {
  const phase = servicePhaseLabel(job);
  if (phase) return phase;
  if (job.status === 'completed') {
    return job.output_files?.length && job.output_files.every(f => f.verified)
      ? t('downloader_bridge', 'Delivered ✓ Verified')
      : t('downloader_bridge', 'Completed — checking delivery');
  }
  if (job.status === 'skipped') return t('downloader_bridge', 'Skipped');
  if (job.status === 'failed') return t('downloader_bridge', 'Failed — {reason}', {
    reason: job.error || t('downloader_bridge', 'Check the log and try again'),
  });
  if (job.status === 'cancelled') return t('downloader_bridge', 'Cancelled');
  if (job.status === 'paused') return t('downloader_bridge', 'Paused');
  if (job.status === 'captcha-waiting') {
    const seconds=verificationSeconds(job);
    return t('downloader_bridge', 'Waiting for manual verification')+
      (seconds===null?'':' · '+verificationTimeLabel(seconds));
  }
  if (job.status === 'downloading' && job.engine === 'streamlink') return job.stop_requested === true
    ? t('downloader_bridge', 'Finalizing recording…') : t('downloader_bridge', 'Recording');
  if (job.status === 'downloading') return downloadingLabel(job, true);
  if (job.status === 'delivering') return t('downloader_bridge', 'Delivering to your destination');
  if (job.status === 'queued') return t('downloader_bridge', 'Queued');
  if (job.status === 'starting') return t('downloader_bridge', 'Starting');
  if (job.status === 'extracting') return t('downloader_bridge', 'Extracting');
  if (job.status === 'post-processing') return t('downloader_bridge', 'Post-processing');
  return job.status ? t('downloader_bridge', 'Unknown status: {status}', {status:job.status})
    : t('downloader_bridge', 'Pending');
}

/** Bubble has a dedicated percentage beside the pause button. */
export function downloadBubbleStatus(job) {
  const phase = servicePhaseLabel(job);
  if (phase) return phase;
  if (job.status !== 'downloading') return downloadStatus(job);
  if (job.engine === 'streamlink') return downloadStatus(job);
  return downloadingLabel(job, false);
}

/**
 * Return only a trusted same-origin Files query string for an owner's verified
 * Nextcloud DAV file. Never reuse the remote HTTP(S) host or auth data.
 * @param {Job} job
 * @returns {string|null}
 */
export function deliveredFilesQuery(job) {
  if (!['completed', 'skipped'].includes(job.status) || !job.owner_id) return null;
  for (const file of job.output_files || []) {
    if (!file.verified || !file.path) continue;
    try {
      const source = new URL(file.path);
      if (!['http:', 'https:'].includes(source.protocol) || source.username || source.password) continue;
      const marker = '/remote.php/dav/files/';
      const index = source.pathname.indexOf(marker);
      if (index < 0) continue;
      const parts = source.pathname.slice(index + marker.length).split('/').map(decodeURIComponent);
      if (parts.length < 2 || parts[0] !== job.owner_id || parts.slice(1).some(
        part => !part || part === '.' || part === '..' || part.includes('/') || part.includes('\\')
      )) continue;
      const folder = '/' + parts.slice(1, -1).join('/');
      let query = '?dir=' + encodeURIComponent(folder);
      if (file.file_id !== null && file.file_id !== undefined && /^\d+$/.test(String(file.file_id))) {
        query += '&openfile=' + encodeURIComponent(String(file.file_id));
      }
      return query;
    } catch {
      // Malformed or potentially cross-user DAV references cannot become links.
    }
  }
  return null;
}
