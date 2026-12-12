import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const surfaces=['bridge.ts','library.ts','dashboard.ts','settings.ts','link-first-dialog.mjs',
  'files-live.mjs','folder-picker-pages.mjs','cookie-vault.ts'];
// Border-right draws the chevron and is explicitly mirrored in RTL.
const physical=/(?:^|[;{])\s*["']?(?:left|right|inset-left|inset-right|margin-left|margin-right|padding-left|padding-right)\s*:/i;

test('directional CSS guard distinguishes physical declarations from logical properties',()=>{
  for(const sample of ['right: 0',"'left: 0'",'margin-right: 4px','padding-left: 8px'])assert.match(sample,physical);
  for(const sample of ['margin-inline-start: 4px','inset-inline-end: 0','border-right: 2px solid'])assert.doesNotMatch(sample,physical);
});

test('active native UI surfaces avoid physical horizontal layout declarations',()=>{
  for(const file of surfaces){
    const source=readFileSync(new URL('../src/'+file,import.meta.url),'utf8');
    const lines=source.split(/\r?\n/).flatMap((line,index)=>physical.test(line)?[`${index+1}: ${line.trim()}`]:[]);
    assert.deepEqual(lines,[],file);
  }
});
