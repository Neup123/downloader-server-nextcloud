import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, readdirSync} from 'node:fs';
import {join, relative} from 'node:path';
import {fileURLToPath} from 'node:url';
import vm from 'node:vm';

const root=fileURLToPath(new URL('../',import.meta.url));
const json=readFileSync(join(root,'l10n/he.json'),'utf8');
const js=readFileSync(join(root,'l10n/he.js'),'utf8');
const catalog=JSON.parse(json);
const keys=catalog.translations;
const placeholders=value=>[...value.matchAll(/\{\w+\}|%(?:\d+\$)?[sd]/g)].map(m=>m[0]).sort();

// Scope: explicit literal t() calls in the native bridge source, not generated
// bundles, historical React UI, dynamic keys, or arbitrary untranslated prose.
function files(dir, suffix) {
  return readdirSync(dir,{withFileTypes:true}).flatMap(entry=>{
    const path=join(dir,entry.name);
    return entry.isDirectory()?files(path,suffix):
      entry.isFile()&&suffix.test(entry.name)?[path]:[];
  });
}

function extract(source, php) {
  const pattern=php
    ? /->t\s*\(\s*(['"])((?:\\.|(?!\1)[^\\\r\n])*)\1/g
    : /\bt\s*\(\s*['"]downloader_bridge['"]\s*,\s*(['"])((?:\\.|(?!\1)[^\\\r\n])*)\1/g;
  return [...source.matchAll(pattern)].map(match=>{
    // Existing native calls use plain strings, escaped quotes or backslashes.
    // Fail explicitly on unfamiliar escaping rather than silently losing keys.
    assert.doesNotMatch(match[2],/\\[^\\'"]/,'Unsupported escape in literal translation: '+match[2]);
    return match[2].replace(/\\([\\'"])/g,'$1');
  });
}

test('native literal extractor handles both quote styles and escaped apostrophes',()=>{
  assert.deepEqual(extract("t('downloader_bridge', 'Don\\'t') + t(\"downloader_bridge\", \"Download\")",false),["Don't","Download"]);
  assert.deepEqual(extract("$l->t('Don\\'t'); $l->t(\"Download\");",true),["Don't","Download"]);
  assert.deepEqual(extract("t('other_app', 'Ignore'); t('downloader_bridge', key)",false),[]);
});

test('both Hebrew catalogs contain unique keys and preserve all named and sprintf placeholders',()=>{
  let actual;
  vm.runInNewContext(js,{OC:{L10N:{register:(domain,translations,pluralForm)=>{
    assert.equal(domain,'downloader_bridge');
    actual={translations,pluralForm};
  }}}});
  assert.deepEqual(JSON.parse(JSON.stringify(actual)),catalog);
  // Catalog format is one JSON-quoted key per line. Checking raw keys prevents
  // JSON.parse and JS object evaluation silently masking duplicate entries.
  for(const [name,source] of [['JSON',json],['JS',js]]){
    const raw=[...source.matchAll(/^\s*("(?:\\.|[^"\\])*")\s*:/gm)]
      .map(m=>JSON.parse(m[1])).filter(k=>k!=='translations'&&k!=='pluralForm');
    assert.equal(raw.length,new Set(raw).size,name+' duplicate catalog keys');
    assert.deepEqual(raw.sort(),Object.keys(keys).sort(),name+' raw/parsed key mismatch');
  }
  for(const [key,value] of Object.entries(keys)){
    assert.equal(typeof value,'string',key);
    assert.deepEqual(placeholders(value),placeholders(key),'Placeholder mismatch: '+key);
  }
  console.log('Hebrew catalog parity and placeholders: '+Object.keys(keys).length+' unique keys PASS');
});

test('all literal native bridge translations have matching Hebrew catalog entries',()=>{
  const sourceFiles=files(join(root,'src'),/\.(?:mjs|js|ts)$/);
  const phpFiles=[...files(join(root,'lib'),/\.php$/),...files(join(root,'templates'),/\.php$/)];
  let jsCalls=0,phpCalls=0;
  const seen=new Set();
  for(const path of [...sourceFiles,...phpFiles]){
    const php=path.endsWith('.php');
    const literals=extract(readFileSync(path,'utf8'),php);
    if(php)phpCalls+=literals.length;else jsCalls+=literals.length;
    for(const key of literals){
      seen.add(key);
      assert.ok(Object.hasOwn(keys,key),relative(root,path)+': missing catalog key '+key);
      assert.equal(typeof keys[key],'string',relative(root,path)+': '+key);
    }
  }
  assert.ok(jsCalls>=250,'Native JS extraction unexpectedly empty/incomplete');
  // Main owns the personal-settings template and localized unified-search
  // provider. Keep the lower bound tied to the promoted PHP surface.
  assert.ok(phpCalls>=18,'Native PHP extraction unexpectedly empty/incomplete');
  console.log('Native catalog extraction: '+sourceFiles.length+' JS/TS and '+phpFiles.length+' PHP files; '+jsCalls+' JS and '+phpCalls+' PHP literal calls; '+seen.size+' unique referenced keys PASS');
});

test('native templates contain no raw user-facing English outside the product name',()=>{
  // Covers literal text nodes and accessibility/placeholder attributes in the
  // active PHP templates. It intentionally excludes the product name
  // "Downloader", PHP-computed values and user-facing strings built in JS;
  // literal JS t() calls are covered by the extraction test above.
  const templateFiles=files(join(root,'templates'),/\.php$/);
  for(const path of templateFiles){
    const source=readFileSync(path,'utf8');
    const rawAttributes=[...source.matchAll(/\b(?:aria-label|placeholder|title)\s*=\s*"([A-Za-z][^"]*)"/g)];
    assert.deepEqual(rawAttributes.map(match=>match[1]),[],relative(root,path)+' raw English attribute');
    const rawText=[...source.matchAll(/>([^<>{}]*[A-Za-z][^<>{}]*)</g)]
      .map(match=>match[1].trim()).filter(Boolean).filter(value=>value!=='Downloader');
    assert.deepEqual(rawText,[],relative(root,path)+' raw English text node');
  }
});
