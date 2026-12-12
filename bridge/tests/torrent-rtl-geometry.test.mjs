import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import vm from 'node:vm';
import {dialogDirection} from '../src/link-first-dialog.mjs';

test('dialog direction follows RTL document language or body without misclassifying LTR languages',()=>{
  for(const language of ['he','he-IL','ar_EG','fa','ur-PK','IW'])assert.equal(dialogDirection(language,'ltr'),'rtl',language);
  for(const language of ['en','de-DE','es',''])assert.equal(dialogDirection(language,'ltr'),'ltr',language);
  assert.equal(dialogDirection('en','rtl'),'rtl');
  assert.equal(dialogDirection('hebrew','ltr'),'ltr');
});

test('torrent view indicator and closed chevron follow real LTR and RTL geometry',async t=>{
  const browser=[process.env.CHROME_BIN,'google-chrome','chromium','chromium-browser'].filter(Boolean).find(name=>{
    const r=spawnSync(name,['--version'],{encoding:'utf8'});
    return !r.error&&r.status===0;
  });
  if(!browser){
    if(process.env.GITHUB_ACTIONS==='true')assert.fail('Chromium is required for torrent geometry');
    return t.skip('Chromium is unavailable');
  }
  const source=readFileSync(new URL('../src/bridge.ts',import.meta.url),'utf8');
  const start=source.indexOf('  style.textContent = [',source.indexOf('function styles()'));
  const end=source.indexOf("  ].join('');",start);
  assert.ok(start>=0&&end>start,'Native bridge CSS array not found');
  const css=vm.runInNewContext(source.slice(source.indexOf('[',start),end+3)).join('');
  const fixture=(direction,view)=>`<div class="dl-link-dialog" dir="${direction}">
    <div class="dl-segmented-toggle" data-view="${view}"><span class="dl-segmented-slider"></span>
    <button class="dl-segmented-button">Tree</button><button class="dl-segmented-button">Flat</button></div>
    <details class="dl-torrent-folder"><summary><span class="dl-torrent-expander"></span></summary></details></div>`;
  const html=`<!doctype html><meta charset="utf-8"><style>${css} *{transition:none!important}</style>
    ${['ltr','rtl'].flatMap(dir=>['tree','flat'].map(view=>fixture(dir,view))).join('')}
    <script>const rows=[...document.querySelectorAll('.dl-link-dialog')].map(row=>{
      const buttons=[...row.querySelectorAll('.dl-segmented-button')];
      const slider=row.querySelector('.dl-segmented-slider').getBoundingClientRect();
      const selected=buttons[row.querySelector('.dl-segmented-toggle').dataset.view==='tree'?0:1].getBoundingClientRect();
      const folder=row.querySelector('.dl-torrent-folder');
      const expander=row.querySelector('.dl-torrent-expander');
      const chevron=new DOMMatrix(getComputedStyle(expander).transform);
      folder.open=true;
      const openChevron=new DOMMatrix(getComputedStyle(expander).transform);
      return {dir:row.dir,view:row.querySelector('.dl-segmented-toggle').dataset.view,
        delta:Math.abs((slider.left+slider.width/2)-(selected.left+selected.width/2)),b:chevron.b,openB:openChevron.b};
    });document.body.dataset.result=encodeURIComponent(JSON.stringify(rows));</script>`;
  let rows;
  if(process.env.PLAYWRIGHT_CORE_PATH){
    const {chromium}=await import(process.env.PLAYWRIGHT_CORE_PATH);
    const instance=await chromium.launch({executablePath:browser,headless:true,
      args:['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--single-process','--no-zygote']});
    try {
      const page=await instance.newPage();await page.setContent(html);
      rows=JSON.parse(decodeURIComponent(await page.locator('body').getAttribute('data-result')));
    } finally {await instance.close();}
  } else {
  const dir=mkdtempSync(join(tmpdir(),'torrent-rtl-'));
  try {
    const path=join(dir,'fixture.html');writeFileSync(path,html);
    const r=spawnSync(browser,['--headless=new','--no-sandbox','--disable-dev-shm-usage','--disable-gpu',
      '--disable-background-networking','--dump-dom','file://'+path],{encoding:'utf8',timeout:20000,maxBuffer:2*1024*1024});
    assert.equal(r.status,0,r.stderr||String(r.error));
    const match=r.stdout.match(/data-result="([^"]+)"/);assert.ok(match,'No browser geometry result');
    rows=JSON.parse(decodeURIComponent(match[1]));
  } finally {rmSync(dir,{recursive:true,force:true});}
  }
  assert.equal(rows.length,4);
  for(const row of rows){
    assert.ok(row.delta<2,JSON.stringify(row));
    assert.ok(row.dir==='rtl'?row.b>0.7:row.b< -0.7,JSON.stringify(row));
    assert.ok(row.openB>0.7,JSON.stringify(row));
  }
});
