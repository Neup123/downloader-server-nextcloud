import test from 'node:test';
import assert from 'node:assert/strict';
import {isMangaTitle,directoryPage,pageMetadata,selectedPageCount,togglePage,chapterPayload,chapterDay,filterChapters} from '../src/chapter-picker.mjs';
const chapter='https://mangadex.org/chapter/00000000-0000-4000-8000-000000000001';
const row={index:2,title:'Chapter 2',chapter_source:chapter,chapter_page_count:3};
const directory={kind:'chapters',extractor:'gallery-dl',offset:0,max_entries:24,has_more:true,next_offset:24,entries:[row]};
test('unresolved metadata is not download authority',()=>{
  assert.ok(isMangaTitle('https://mangadex.org/title/01234567-89ab-cdef-0123-456789abcdef/example'));
  assert.ok(!isMangaTitle('https://mangadex.org.evil.example/title/01234567-89ab-cdef-0123-456789abcdef'));
  assert.deepEqual(directoryPage(directory,0),{rows:[row],next:24});
  assert.throws(()=>directoryPage({...directory,entries:[{...row,selection_id:'a'.repeat(64)}]},0));
  assert.throws(()=>directoryPage({...directory,entries:[{...row,chapter_source:chapter+'?token=abc'}]},0));
});
test('all-except selection preserves unseen pages; partial mode uses stable identities',()=>{
  const id='a'.repeat(64);
  let state=togglePage({all:true,ids:new Set()},id,false);
  assert.equal(selectedPageCount(row,state),2);
  state=togglePage(state,id,true);assert.equal(selectedPageCount(row,state),3);
  state=togglePage(undefined,id,true);assert.equal(selectedPageCount(row,state),1);
  assert.equal(chapterPayload(chapter,null,[id],true).overrides.gallery_pack_cbz,true);
  assert.deepEqual(chapterPayload(chapter,'/Comics',[id],false).overrides,{gallery_item_ids:[id]});
  const page={kind:'playlist',extractor:'gallery-dl',chapter_cbz:true,offset:0,has_more:false,next_offset:null,entries:[{index:1,selection_id:id}]};
  assert.equal(pageMetadata(page,0).rows[0].selection_id,id);
  assert.throws(()=>pageMetadata({...page,chapter_cbz:false},0));
});

test('publication filtering preserves source order and never guesses missing dates',()=>{
  const dated={...row,timestamp:1797228000};
  const old={...row,title:'Old',timestamp:1796083200};
  assert.equal(chapterDay(dated),'2026-12-14');assert.equal(chapterDay(row),'');
  assert.deepEqual(filterChapters([dated,row,old],'','2026-12-10','2026-12-14'),[dated]);
  assert.deepEqual(filterChapters([dated,row,old],'','','',2),[dated,row]);
  assert.throws(()=>directoryPage({...directory,entries:[{...row,timestamp:'secret'}]},0));
});
