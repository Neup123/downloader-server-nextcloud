import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {decodeGrants,grantPatch} from '../src/entitlement-picker.mjs';

test('exact grants only; unchanged fields are never resubmitted',()=>{
  const saved=decodeGrants({allowed_users:'alice, admin',allowed_groups:'staff'});
  const draft=decodeGrants({allowed_users:'alice, admin, bob',allowed_groups:'staff'});
  assert.deepEqual(grantPatch(saved,draft),{allowed_users:'admin,alice,bob'});
  assert.deepEqual(grantPatch(draft,draft),{});
  assert.deepEqual(grantPatch(saved,decodeGrants({allowed_users:'',allowed_groups:'staff'})),{allowed_users:''});
  assert.throws(()=>decodeGrants({allowed_users:[],allowed_groups:''}));
});
test('admin settings are native and use only signed gateway',()=>{
  const xml=readFileSync(new URL('../appinfo/info.xml',import.meta.url),'utf8');
  const php=readFileSync(new URL('../lib/Settings/AdminSettings.php',import.meta.url),'utf8');
  const ui=readFileSync(new URL('../src/entitlement-picker.mjs',import.meta.url),'utf8');
  assert.match(xml,/<admin>OCA\\DownloaderBridge\\Settings\\AdminSettings<\/admin>/);
  assert.match(php,/isAdmin\(\$uid\)/);
  assert.match(ui,/api\('\/entitlements','PUT',patch\)/);
  assert.doesNotMatch(ui,/innerHTML|localStorage|X-API-Key|DOWNLOADER_API_TOKEN/);
});
