import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join,relative} from 'node:path';

const root=fileURLToPath(new URL('../',import.meta.url));
const nativeSurfaces=[
  'src/bridge.ts',
  'src/library.ts',
  'src/dashboard.ts',
  'src/settings.ts',
  'src/link-first-dialog.mjs',
  'src/files-live.mjs',
  'src/folder-picker-pages.mjs',
  'src/cookie-vault.ts',
];

// These properties encode physical layout direction. Border-right is
// intentionally excluded: the torrent expander draws a chevron with it and
// explicitly mirrors that glyph under :dir(rtl).
const physicalLayout=/(?:^|[;{])\s*["']?(?:left|right|inset-left|inset-right|margin-left|margin-right|padding-left|padding-right)\s*:/i;

test('physical CSS layout directions are rejected by the source guard',()=>{
  assert.match('right: 0',physicalLayout);
  assert.match("'left: 0'",physicalLayout);
  assert.match("'margin-right: 4px'",physicalLayout);
  assert.match('margin-left: 4px',physicalLayout);
  assert.match('padding-right: 8px',physicalLayout);
  assert.doesNotMatch('margin-inline-start: 4px',physicalLayout);
  assert.doesNotMatch('inset-inline-end: 0',physicalLayout);
  assert.doesNotMatch('border-right: 2px solid currentColor',physicalLayout);
});

test('active native UI surfaces contain no physical directional layout properties',()=>{
  for(const path of nativeSurfaces){
    const source=readFileSync(join(root,path),'utf8');
    const lines=source.split(/\r?\n/);
    const violations=[];
    lines.forEach((line,index)=>{
      // Only inspect CSS declaration-shaped properties, not prose/comments.
      if(physicalLayout.test(line)){
        violations.push((index+1)+': '+line.trim());
      }
    });
    assert.deepEqual(violations,[],relative(root,join(root,path))+' must use CSS logical properties');
  }
  console.log('Native RTL source guard: '+nativeSurfaces.length+' active JS/TS surfaces contain no physical layout directions PASS');
});
