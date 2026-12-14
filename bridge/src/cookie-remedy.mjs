import {t} from './download-labels.mjs';

// A vault deep link contains only the source hostname, never path/query credentials.
export function cookieVaultHref(value, generateUrl) {
  let site = '';
  try {
    const source = new URL(value);
    if (['http:', 'https:'].includes(source.protocol) && !source.username && !source.password)
      site = source.hostname;
  } catch { /* A legacy or invalid source still gets the generic vault link. */ }
  const query = site ? '?' + new URLSearchParams({cookie_site: site}).toString() : '';
  return generateUrl('/settings/user/downloader') + query + '#downloader-site-cookies';
}

// Only a typed current-attempt failure can offer this remedy. Older servers,
// unrelated failures and stale reasons on nonfailed jobs remain unchanged.
export function appendCookieRemedy(host, job, generateUrl) {
  if (job?.status !== 'failed' || job?.failure_reason !== 'cookie_auth_required') return;
  const link = document.createElement('a');
  link.href = cookieVaultHref(job.url, generateUrl);
  link.textContent = t('downloader_bridge', 'Site cookies');
  host.append(link);
}

export function appendCookieRequirementHint(host, source, generateUrl) {
  const link = document.createElement('a');
  link.href = cookieVaultHref(source, generateUrl);
  link.textContent = t('downloader_bridge', 'here');
  host.append(document.createTextNode(t('downloader_bridge', 'This link needs valid site cookies. Add or update them') + ' '), link, document.createTextNode('.'));
}
