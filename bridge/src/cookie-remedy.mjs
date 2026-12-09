import {t} from './download-labels.mjs';

// Only a typed current-attempt failure can offer this remedy. Older servers,
// unrelated failures and stale reasons on nonfailed jobs remain unchanged.
export function appendCookieRemedy(host, job, generateUrl) {
  if (job?.status !== 'failed' || job?.failure_reason !== 'cookie_auth_required') return;
  const link = document.createElement('a');
  link.href = generateUrl('/settings/user/downloader') + '#downloader-site-cookies';
  link.textContent = t('downloader_bridge', 'Site cookies');
  host.append(link);
}
