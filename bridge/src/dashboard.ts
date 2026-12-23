/** Native Nextcloud Dashboard widget; fetches only current signed-in user's jobs. */
import { downloadTitle, downloadHistoryStatus, downloadStatusDetail, deliveredFilesQuery, downloadSymbol, downloadAmount, recordingCanStop, recordingStopLabel, t } from './download-labels.mjs';
import { showLinkDialog } from './link-first-dialog.mjs';
import {isTerminalJobState} from './job-states.generated.mjs';
import {appendCookieRemedy} from './cookie-remedy.mjs';
type Oc = {generateUrl: (path: string) => string; requestToken?: string};
type Job = {
  id: string; url: string; status: string; created_at: string;
  owner_id?: string; engine?: string; output_engine?:string|null; can_stop?:boolean; stop_requested?:boolean;
  progress?: {percent?: number; downloaded_bytes?: number; speed_bytes_per_second?: number; phase?:string; service?:string};
  error?: string | null; log_text?: string;
  failure_reason?: string | null;
  output_files?: {filename:string;size_bytes?:number;path?:string;verified?:boolean;file_id?:string|number}[];
};
type Dashboard = {register: (id: string, render: (el: HTMLElement) => void) => void};
const host = window as unknown as {OC?: Oc; OCA?: {Dashboard?: Dashboard}};
const elem = <K extends keyof HTMLElementTagNameMap>(name: K, text = ''): HTMLElementTagNameMap[K] => {
  const n = document.createElement(name);
  n.textContent = text;
  return n;
};
function apiRoot(): string {
  const oc = host.OC;
  if (!oc?.generateUrl) throw new Error(t('downloader_bridge', 'Nextcloud routing unavailable'));
  return oc.generateUrl('/apps/app_api/proxy/downloader-server-nextcloud/user/api');
}
async function api<T>(url: string, method = 'GET', data?: object): Promise<T> {
  const response = await fetch(apiRoot() + url, {
    method, credentials: 'same-origin', headers: {
      'OCS-APIRequest': 'true',
      ...(host.OC?.requestToken ? {requesttoken: host.OC.requestToken} : {}),
      ...(data === undefined ? {} : {'Content-Type': 'application/json'}),
    },
    ...(data === undefined ? {} : {body: JSON.stringify(data)}),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as {detail?: unknown} | null;
    const detail = typeof body?.detail === 'string' ? body.detail : t('downloader_bridge', 'Downloader is unavailable. Retry in a moment.');
    throw Object.assign(new Error(detail),{httpStatus:response.status});
  }
  return await response.json() as T;
}
/** Core JobCard structure, styled with native Nextcloud colors and focus cues. */
const CARD_STYLE = `
.downloader-dashboard-content{display:flex;flex-direction:column;flex:1 1 auto;min-height:0;min-width:0;max-height:100%;max-width:100%;box-sizing:border-box;overflow:hidden;color:var(--color-main-text,#222)}
.downloader-dashboard-content .job-list{display:grid;gap:0;flex:1 1 0;min-height:0;max-height:380px;overflow-y:auto;overflow-x:hidden;margin-top:8px}
.downloader-dashboard-content .job-row{display:flex;gap:6px;align-items:center;min-width:0;padding:2px 0;border-bottom:1px solid var(--color-border,#ddd)}
.downloader-dashboard-content .job-card-icon{width:24px;height:24px;flex:0 0 24px;display:grid;place-items:center;border-radius:6px;background:var(--color-background-dark,#eee);font-size:15px}
.downloader-dashboard-content .job-card-icon img{display:block;max-width:100%;max-height:100%;object-fit:cover;border-radius:8px;position:absolute;inset:0;width:24px;height:24px}
.downloader-dashboard-content .job-card-icon{position:relative;overflow:hidden}
.downloader-dashboard-content .job-card-info{flex:1;min-width:0;display:grid;gap:1px}
.downloader-dashboard-content .job-card-title{display:block;max-width:100%;font-size:12px;line-height:1.1;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.downloader-dashboard-content .job-card-state{display:block;max-width:100%;font-size:11px;line-height:1.1;color:var(--color-text-maxcontrast,#666);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.downloader-dashboard-content .job-actions{display:flex;align-items:center;gap:2px;flex:0 0 auto}
.downloader-dashboard-content .job-actions button,.downloader-dashboard-content .job-actions summary{width:24px;height:24px;display:grid;place-items:center;padding:0;border:0;border-radius:6px;background:transparent;color:inherit;cursor:pointer;list-style:none}
.downloader-dashboard-content .job-actions :is(button,summary):hover{background:var(--color-background-hover,#ddd)}
.downloader-dashboard-content .job-menu{position:relative;flex:0 0 20px}
.downloader-dashboard-content .job-menu summary{width:20px;height:24px;font-size:21px;font-weight:800;line-height:1;background:transparent!important;border:0!important;border-radius:0;padding:0}
.downloader-dashboard-content .job-menu summary:hover{background:transparent!important;color:var(--color-primary,#377bd1)}
.downloader-dashboard-content .job-menu summary::-webkit-details-marker{display:none}
.downloader-dashboard-content .job-menu-items{position:absolute;z-index:100;inset-inline-end:0;inset-block-start:100%;width:max-content;min-width:160px;padding:5px;display:grid;gap:2px;border:1px solid var(--color-border,#aaa);border-radius:9px;background:var(--color-main-background,#fff);box-shadow:0 6px 24px #0003}
.downloader-dashboard-content .job-menu-items button{width:100%;min-height:34px;display:block;text-align:start;padding:6px 10px;font-size:12px}
.downloader-dashboard-content .mini-progress{width:100%;height:2px}
.downloader-dashboard-content :is(button,a,summary):focus-visible{outline:3px solid var(--color-primary,#377bd1);outline-offset:2px}
.downloader-widget-dialog[open]{position:fixed!important;inset:0!important;margin:auto!important;width:min(540px,calc(100vw - 32px));max-width:calc(100vw - 32px);max-height:calc(100dvh - 32px);overflow:auto;padding:22px;border:1px solid var(--color-border,#aaa);border-radius:12px;background:var(--color-main-background,#fff);color:var(--color-main-text,#222)}
.downloader-widget-dialog::backdrop{background:#0008}
.downloader-widget-dialog pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:240px;overflow-y:auto}
.downloader-widget-dialog .job-modal-actions{display:flex;justify-content:flex-end;gap:8px}
`;

function renderDashboard(element: HTMLElement) {
  const area = elem('section');
  area.className = 'downloader-dashboard-content';
  // CSS is scoped to the widget instead of mutating Nextcloud global styles.
  const cardStyle = elem('style');
  cardStyle.textContent = CARD_STYLE;
  area.append(cardStyle);
  const history = elem('a', t('downloader_bridge', 'Open history'));
  history.href = host.OC!.generateUrl('/apps/downloader_bridge/library');
  history.style.display = 'block';
  history.style.padding = '8px 0';
  const quick = elem('form');
  quick.style.cssText = 'display:grid;gap:8px;margin-bottom:15px';
  const label = elem('label', t('downloader_bridge', 'Quick download link'));
  label.style.cssText = 'display:grid;gap:7px;font-size:13px';
  const field = elem('input');
  // A magnet URI is not HTTP: accept the text to display the disabled state.
  field.type = 'text'; field.required = true;
  field.placeholder = 'https://example.org/file';
  field.setAttribute('aria-label', t('downloader_bridge', 'Link to download into my Files'));
  field.style.cssText = 'width:100%;min-height:44px;padding:9px;border:1px solid var(--color-border,#777);border-radius:8px';
  const submit = elem('button', t('downloader_bridge', 'Download'));
  submit.type = 'submit';
  submit.style.cssText = 'padding:9px 12px;min-height:44px;cursor:pointer';
  const feedback = elem('p'); feedback.setAttribute('role', 'status');
  feedback.style.cssText = 'margin:0;font-size:12px';
  label.append(field); quick.append(label, submit, feedback);
  const list = elem('div');
  list.className = 'job-list';
  area.append(quick, history, list);
  // The Dashboard is just another entrypoint into the content-aware,
  // signed link-first workflow. It must never submit directly to /jobs.
  submit.textContent = t('downloader_bridge', 'Review download');
  quick.addEventListener('submit', event => {
    event.preventDefault();
    const source = field.value.trim();
    if (!source) {
      feedback.textContent = t('downloader_bridge', 'Paste a link to check it before downloading.');
      field.focus();
      return;
    }
    showLinkDialog({
      folder: null, suggested: source, api,
      notify: (message: string) => {feedback.textContent = message;},
      queued: () => {
        field.value = '';
        window.dispatchEvent(new Event('downloader:job-queued'));
        void refresh();
      },
    });
  });
  // Nextcloud gives .panel a fixed card height. Bound its content flex child to
  // the space below the card header; clipping only this child is insufficient
  // when its auto height extends beyond the card (QA: 144px overflow).
  const panel = element.closest<HTMLElement>('.panel');
  if (panel) {
    panel.style.display = 'flex';
    panel.style.flexDirection = 'column';
    panel.style.minHeight = '0';
    panel.style.boxSizing = 'border-box';
    panel.style.overflow = 'hidden';
  }
  // Nextcloud 35 sets height:424px on .panel--content, not .panel;
  // mobile uses auto height. Preserve that intrinsic basis: a zero basis
  // on the content or mount collapses a solitary auto-height panel.
  const panelContent = element.closest<HTMLElement>('.panel--content');
  if (panelContent && panel) {
    panelContent.style.display = 'flex';
    panelContent.style.flexDirection = 'column';
    panelContent.style.flex = '1 1 auto';
    panelContent.style.minHeight = '0';
    panelContent.style.minWidth = '0';
    panelContent.style.overflow = 'hidden';
  }
  element.style.display = 'flex';
  element.style.flexDirection = 'column';
  element.style.flex = '1 1 auto';
  element.style.minHeight = '0';
  element.style.maxHeight = '100%';
  element.style.boxSizing = 'border-box';
  element.style.overflow = 'hidden';
  element.replaceChildren(area);
  let active = true;
  let refreshing = false;
  async function runAction(job: Job, action: 'cancel'|'retry'|'redeliver'|'stop') {
    try {
      await api('/jobs/' + encodeURIComponent(job.id) + '/' + action, 'POST');
      feedback.textContent = action === 'stop' ? t('downloader_bridge', 'Finalizing recording…')
        : action === 'cancel' ? t('downloader_bridge', 'Download cancelled.')
          : t('downloader_bridge', 'Download queued. Follow progress in Downloads.');
      await refresh();
    } catch (error) {
      feedback.textContent = error instanceof Error ? error.message : t('downloader_bridge', 'Could not update download.');
    }
  }
  async function copySource(job: Job) {
    try {
      await navigator.clipboard.writeText(job.url);
      feedback.textContent = t('downloader_bridge', 'Source link copied.');
    } catch { feedback.textContent = t('downloader_bridge', 'Unable to copy source link in this browser.'); }
  }
  function showDetails(job: Job) {
    const dialog = elem('dialog');
    dialog.className = 'downloader-widget-dialog';
    const heading = elem('h2', downloadTitle(job));
    heading.id = 'downloader-widget-modal-heading';
    dialog.setAttribute('aria-labelledby', heading.id);
    const status = elem('p', downloadStatusDetail(job));
    const source = elem('p', t('downloader_bridge', 'Source: {url}', {url: job.url}));
    source.style.overflowWrap = 'anywhere';
    dialog.append(heading, status, source);
    if (job.error) dialog.append(elem('p', job.error));
    appendCookieRemedy(dialog,job,path=>host.OC!.generateUrl(path));
    if (job.output_files?.length) {
      dialog.append(elem('h3', t('downloader_bridge', 'Delivered files')));
      for (const file of job.output_files) {
        dialog.append(elem('p', file.filename + ' · ' + downloadAmount(file.size_bytes) +
          ' · ' + (file.verified ? t('downloader_bridge', 'Verified') : t('downloader_bridge', 'Awaiting verification'))));
      }
    }
    const log = elem('details');
    log.append(elem('summary', t('downloader_bridge', 'Technical log (advanced)')), elem('pre', job.log_text || t('downloader_bridge', 'No log output.')));
    dialog.append(log);
    const actions = elem('div'); actions.className = 'job-modal-actions';
    const close = elem('button', t('downloader_bridge', 'Close')); close.type = 'button';
    close.addEventListener('click', () => dialog.close());
    actions.append(close); dialog.append(actions);
    document.body.append(dialog);
    dialog.addEventListener('close', () => dialog.remove(), {once: true});
    // The host Dashboard can consume Escape before the browser's implicit
    // dialog cancel action. Handle it locally while this modal owns focus.
    dialog.addEventListener('click', event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right
        || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    });
    dialog.addEventListener('keydown', event => {
      if (event.key === 'Escape' && dialog.open) {
        event.preventDefault();
        event.stopPropagation();
        dialog.close();
      }
    });
    dialog.showModal();
  }
  function rowFor(job: Job) {
    const row = elem('article');
    row.className = 'job-row job-' + job.status;
    row.setAttribute('data-job-id', job.id);
    const icon = elem('span', downloadSymbol(job)); icon.className = 'job-card-icon';
    icon.setAttribute('aria-hidden', 'true');
    // A verified Nextcloud file ID is all that is needed for a signed-in
    // user's native preview. Do not use arbitrary remote thumbnail URLs.
    const verifiedFile = (job.output_files || []).find(file =>
      file.verified && file.file_id !== undefined
      && /^\d{1,32}$/.test(String(file.file_id)));
    if (verifiedFile) {
      const preview = elem('img');
      preview.alt = '';
      preview.loading = 'lazy';
      preview.width = 24;
      preview.height = 24;
      preview.src = host.OC!.generateUrl('/core/preview') + '?fileId='
        + encodeURIComponent(String(verifiedFile.file_id)) + '&x=96&y=96&a=true';
      preview.addEventListener('error', () => preview.remove(), {once: true});
      icon.append(preview);
    }

    const info = elem('div'); info.className = 'job-card-info';
    const title = elem('button', downloadTitle(job)); title.className = 'job-card-title';
    title.style.cssText = 'border:0;padding:0;background:transparent;color:inherit;text-align:start;cursor:pointer';
    title.title = downloadTitle(job);
    title.addEventListener('click', () => {
      if(job.status==='captcha-waiting')window.location.href=host.OC!.generateUrl('/apps/downloader_bridge/library')+'?job='+encodeURIComponent(job.id);
      else showDetails(job);
    });
    const state = elem('span', downloadHistoryStatus(job)); state.className = 'job-card-state';
    state.title = downloadStatusDetail(job);
    info.append(title, state);
    if (!isTerminalJobState(job.status)) {
      const progress = elem('progress'); progress.className = 'mini-progress';
      progress.max = 100;
      if (job.engine !== 'streamlink') progress.value = Math.max(0, Math.min(100, Number(job.progress?.percent || 0)));
      progress.setAttribute('aria-label', t('downloader_bridge', 'Progress for {name}', {name: downloadTitle(job)}));
      info.append(progress);
    }
    const actions = elem('div'); actions.className = 'job-actions';
    const operation = ['completed','skipped'].includes(job.status) ? 'redeliver'
      : isTerminalJobState(job.status) ? 'retry' : recordingCanStop(job) ? 'stop' : 'cancel';
    const rerun = elem('button', operation === 'redeliver' ? '↻' : operation === 'retry' ? '⟳' : operation === 'stop' ? '■' : '×');
    rerun.type = 'button';
    rerun.title = operation === 'redeliver' ? t('downloader_bridge', 'Deliver again')
      : operation === 'retry' ? t('downloader_bridge', 'Try again')
        : operation === 'stop' ? recordingStopLabel() : t('downloader_bridge', 'Cancel download');
    rerun.setAttribute('aria-label', rerun.title);
    rerun.addEventListener('click', () => {void runAction(job, operation);});
    actions.append(rerun);
    const more = elem('details'); more.className = 'job-menu';
    const summary = elem('summary', '⋮');
    summary.title = t('downloader_bridge', 'More actions');
    summary.setAttribute('aria-label', t('downloader_bridge', 'More actions for {name}', {name: downloadTitle(job)}));
    const menu = elem('div'); menu.className = 'job-menu-items';
    function item(label: string, click: () => void) {
      const button = elem('button', label); button.type = 'button'; button.title = label;
      button.addEventListener('click', () => {more.open = false; click();});
      menu.append(button);
    }
    const query = deliveredFilesQuery(job);
    if (query) item(t('downloader_bridge', 'Open in Files'), () => {
      window.location.href = host.OC!.generateUrl('/apps/files/files') + query;
    });
    if (operation === 'stop') item(t('downloader_bridge', 'Cancel download'), () => {void runAction(job, 'cancel');});
    item(t('downloader_bridge', 'View details'), () => showDetails(job));
    item(t('downloader_bridge', 'Copy source link'), () => {void copySource(job);});
    item(t('downloader_bridge', 'Remove from history'), () => {void (async () => {
      try {
        await api('/jobs/' + encodeURIComponent(job.id) + '/hide', 'POST');
        feedback.textContent = t('downloader_bridge', 'Removed from your history. Files were not deleted.');
        await refresh();
      } catch (error) {feedback.textContent = error instanceof Error ? error.message : t('downloader_bridge', 'Could not remove entry.');}
    })();});
    more.append(summary, menu); actions.append(more);
    row.append(icon, info, actions);
    return row;
  }

  async function refresh() {
    if (!active || !element.isConnected || refreshing) return;
    refreshing = true;
    try {
      const jobs = await api<Job[]>('/jobs?limit=50');
      // A refresh must update data without changing what the reader opened.
      // Capture the live DOM immediately before replacement, so even scroll
      // changes during an in-flight request are retained.
      const scroll = list.scrollTop;
      const menus = new Set([...list.querySelectorAll<HTMLElement>('.job-row')]
        .filter(row => row.querySelector<HTMLDetailsElement>('.job-menu')?.open)
        .map(row => row.dataset.jobId || ''));
      const focused = document.activeElement?.closest<HTMLElement>('.job-row');
      const focusId = focused?.dataset.jobId;
      const focusMenu = focused?.querySelector<HTMLDetailsElement>('.job-menu')?.contains(document.activeElement) ?? false;
      list.replaceChildren(...(jobs.length ? jobs.map(rowFor) : [elem('p', t('downloader_bridge', 'No downloads yet. Add a link to get started.'))]));
      for (const row of list.querySelectorAll<HTMLElement>('.job-row')) {
        if (menus.has(row.dataset.jobId || '')) {
          const menu = row.querySelector<HTMLDetailsElement>('.job-menu');
          if (menu) menu.open = true;
        }
      }
      list.scrollTop = scroll;
      // Restore keyboard interaction to the same menu when it still exists.
      if (focusId && focusMenu) {
        for (const row of list.querySelectorAll<HTMLElement>('.job-row')) {
          if (row.dataset.jobId === focusId) {
            row.querySelector<HTMLElement>('.job-menu summary')?.focus({preventScroll: true});
            break;
          }
        }
      }
    } catch {
      list.replaceChildren(elem('p', t('downloader_bridge', 'Downloader is unavailable. Retry in a moment.')));
    } finally {
      refreshing = false;
    }
  }
  window.addEventListener('downloader:job-queued', () => {void refresh();});
  window.addEventListener('downloader:jobs-updated', () => {void refresh();});
  void refresh();
  const timer = window.setInterval(() => {
    if (!active || !element.isConnected) {
      active = false;
      window.clearInterval(timer);
      return;
    }
    void refresh();
  }, 5000);
}

function register() {
  host.OCA?.Dashboard?.register('downloader_bridge', renderDashboard);
}
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', register, {once: true});
} else {
  register();
}
