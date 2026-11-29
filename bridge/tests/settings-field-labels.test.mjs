import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {settingLabel} from '../src/settings-field-labels.mjs';
import {reconcileSettingsPatch} from '../src/settings-reconcile.mjs';
import {CONTENT_ROUTES} from '../src/content-routes.mjs';

const catalog=JSON.parse(readFileSync(new URL('../l10n/he.json',import.meta.url),'utf8')).translations;
const fields={
  "destination_folder": "Default Files folder",
  "destination_routes.video": "Video folder",
  "destination_routes.audio": "Audio folder",
  "destination_routes.images": "Images / galleries folder",
  "destination_routes.manga": "Manga / comics folder",
  "destination_routes.direct": "Direct files folder",
  "destination_routes.torrent": "Torrents folder",
  "existing_file_behavior": "Existing-file behaviour",
  "header_indicator_visibility": "Header indicator visibility",
  "dropdown_content": "Dropdown content",
  "default_video_quality": "Default video quality",
  "default_audio_quality": "Default audio quality",
  "app_password": "Dedicated Files password",
  "notify_finished": "Notify me when a download finishes",
  "notify_failed": "Notify me if a download fails",
  "engine_settings": "Engine settings JSON"
};

test('settings form and reconciliation share translated labels without changing API keys',()=>{
  const previous=globalThis.t;
  try {
    delete globalThis.t;
    for(const [key,label] of Object.entries(fields))assert.equal(settingLabel(key),label);
    globalThis.t=(app,key)=>{assert.equal(app,'downloader_bridge');return catalog[key]||key;};
    for(const [key,label] of Object.entries(fields)){
      assert.equal(settingLabel(key),catalog[label]);
      assert.notEqual(settingLabel(key),key);
    }
    for(const route of CONTENT_ROUTES)assert.ok(fields['destination_routes.'+route.id],route.id);
    const outcome=reconcileSettingsPatch({notify_failed:false, destination_routes:{audio:'New'}, app_password:'synthetic'},{
      notify_failed:true, destination_route_overrides:{},app_password_configured:true
    });
    assert.deepEqual(outcome.pending,['notify_failed','destination_routes.audio']);
    assert.deepEqual(outcome.unverified,['app_password']);
    assert.deepEqual(outcome.pending.map(settingLabel),[catalog['Notify me if a download fails'],catalog['Audio folder']]);
    assert.deepEqual(outcome.unverified.map(settingLabel),[catalog['Dedicated Files password']]);
    assert.equal(settingLabel('future_field'),'future_field');
  } finally {if(previous===undefined)delete globalThis.t;else globalThis.t=previous;}
  const source=readFileSync(new URL('../src/settings.ts',import.meta.url),'utf8');
  for(const key of ['applied','pending','unverified'])assert.ok(source.includes('outcome.'+key+".map(settingLabel).join(', ')"));
});
