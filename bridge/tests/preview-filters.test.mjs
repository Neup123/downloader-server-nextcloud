import test from 'node:test';
import assert from 'node:assert/strict';
import {previewDay,filterLoadedRows} from '../src/preview-filters.mjs';
test('date filters and newest-first view never alter source identity or mutate input',()=>{
  const rows=[{index:1,title:'old',upload_date:'20240229'},{index:2,title:'unknown'},{index:3,title:'new',timestamp:1730000000},{index:4,title:'bad',upload_date:'20240230'}];
  assert.equal(previewDay(rows[0]),'2024-02-29');assert.equal(previewDay(rows[3]),'');
  assert.deepEqual(filterLoadedRows(rows,'','','',Infinity,{newestFirst:true}).map(r=>r.index),[3,1,2,4]);
  assert.deepEqual(filterLoadedRows(rows,'','2024-03-01','2024-12-01').map(r=>r.index),[3]);
  assert.deepEqual(rows.map(r=>r.index),[1,2,3,4]);
});
