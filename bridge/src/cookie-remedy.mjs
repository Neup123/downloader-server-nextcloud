import {t} from './download-labels.mjs';

// Only a typed current-attempt failure can offer this remedy. Older servers,
// unrelated failures and stale reasons on nonfailed jobs remain unchanged.
export function appendCookieRemedy(host, job, generateUrl) {
  if (job?.status !== 'failed' || job?.failure_reason !== 'cookie_auth_required') return;
  const link = document.createElement('a');
  let site = '';
  try {
    const source = new URL(job.url);
    if (['http:', 'https:'].includes(source.protocol) && !source.username && !source.password)
      site = source.hostname;
  } catch { /* A legacy or invalid source still gets the generic vault link. */ }
  const query = site ? '?' + new URLSearchParams({cookie_site: site}).toString() : '';
  link.href = generateUrl('/settings/user/downloader') + query + '#downloader-site-cookies';
  link.textContent = t('downloader_bridge', 'Site cookies');
  host.append(link);
}
