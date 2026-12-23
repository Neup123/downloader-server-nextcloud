import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, existsSync} from 'node:fs';

const source = readFileSync(new URL('../src/library.ts', import.meta.url),'utf8');
const php = readFileSync(new URL('../lib/Controller/LibraryController.php', import.meta.url),'utf8');
const route = readFileSync(new URL('../appinfo/routes.php', import.meta.url),'utf8');

test('native Library belongs to Nextcloud and never loads standalone Core UI',()=>{
  assert.match(route,/library#index/);
  assert.match(php,/TemplateResponse/);
  assert.match(php,/EntitlementPolicy::allows/);
  assert.match(source,/\/apps\/app_api\/proxy\/downloader-server-nextcloud\/user\/api/);
  assert.doesNotMatch(source,/X-API-Key|DOWNLOADER_API_TOKEN|\/api\/v1\/jobs/);
});
test('Library exposes owner-only search, filter, pagination and native actions',()=>{
  for(const feature of ['Search downloads','Name or source link','All downloads',
    'Active','Delivered','Failed or cancelled','Show more downloads',
    'Retry all failed','Clear history','Files were not deleted','View details',
    'Open in Files','downloader-library-modal','dlg.showModal()']){
    assert.ok(source.includes(feature),feature);
  }
  assert.match(source,/URLSearchParams/);
  assert.match(source,/clear-history/);
  assert.match(source,/retry-failed/);
});

test('top-level Library GET is CSRF-exempt while remaining owner-entitled', () => {
  assert.match(route, /'verb' => 'GET'/);
  assert.match(php, /use OCP\\AppFramework\\Http\\Attribute\\NoCSRFRequired;/);
  assert.match(php, /#\[NoAdminRequired\]\s*#\[NoCSRFRequired\]\s*public function index\(/);
  assert.match(php, /EntitlementPolicy::allows/);
});

test('empty unfiltered Library provides a new-download action using the shared dialog',()=>{
  assert.match(source,/import \{ showLinkDialog \} from '\.\/link-first-dialog\.mjs'/);
  assert.match(source,/const startDownload = \(\) => showLinkDialog\(/);
  assert.match(source,/New download/);
  assert.match(source,/start\.addEventListener\('click',startDownload\)/);
  assert.match(source,/state\.value==='all' && !search\.value\.trim\(\)/);
  assert.match(source,/No downloads match your search or filter/);
  assert.match(source,/downloader:jobs-updated/);
});

test('My downloads has a permanent Nextcloud app navigation entry',()=>{
  const info=readFileSync(new URL('../appinfo/info.xml',import.meta.url),'utf8');
  assert.match(info,/<navigations>/);
  assert.match(info,/<name>My downloads<\/name>/);
  assert.match(info,/<route>downloader_bridge\.library\.index<\/route>/);
  assert.match(info,/<icon>app\.svg<\/icon>/);
  const icon=readFileSync(new URL('../img/app.svg',import.meta.url),'utf8');
  assert.match(icon,/<svg /);
  // Packaging must ship the icon, or the navigation entry renders blank.
  for(const workflow of ['bridge-package.yml','publish-exapp-commit-image.yml']){
    const url=new URL('../../.github/workflows/'+workflow,import.meta.url);
    // The bridge-only package mount has no .github tree; the full-repo
    // Python packaging contract tests cover the workflows there.
    if(!existsSync(url))continue;
    const yaml=readFileSync(url,'utf8');
    assert.match(yaml,/bridge\/l10n bridge\/img/,workflow);
  }
});
