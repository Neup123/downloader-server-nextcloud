import {filesJobRequest,validGalleryIdentity,MAX_GALLERY_SELECTION} from './files-dialog-payload.mjs';
import {t,localizedNumber,regionalLocale} from './download-labels.mjs';

const PAGE=24,MAX_OFFSET=1000,MAX_CHAPTERS=20;
const UUID='[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
const TITLE=new RegExp('^https://(?:www\\.)?mangadex\\.org/(?:title|manga)/'+UUID+'(?:/[^/?#]+)?/?$');
const CHAPTER=new RegExp('^https://mangadex\\.org/chapter/'+UUID+'$');
export const isMangaTitle=url=>typeof url==='string'&&TITLE.test(url);
export function directoryPage(value,offset){
  if(value?.kind!=='chapters'||value.extractor!=='gallery-dl'||value.offset!==offset||
      value.max_entries!==PAGE||typeof value.has_more!=='boolean'||!Array.isArray(value.entries)||
      value.entries.length>PAGE||value.next_offset!==(value.has_more?offset+PAGE:null))throw Error('Invalid directory page');
  let previous=offset;const seen=new Set();
  for(const row of value.entries){
    if(!Number.isInteger(row?.index)||row.index<=previous||row.index>offset+PAGE||
      typeof row.title!=='string'||!row.title||!CHAPTER.test(row.chapter_source)||
      !Number.isSafeInteger(row.chapter_page_count)||row.chapter_page_count<1||
      seen.has(row.chapter_source)||row.selection_id!=null||
      (row.timestamp!=null&&!validTimestamp(row.timestamp)))throw Error('Invalid chapter metadata');
    previous=row.index;seen.add(row.chapter_source);
  }
  return {rows:value.entries,next:value.next_offset};
}
export function pageMetadata(value,offset){
  if(value?.kind!=='playlist'||value.extractor!=='gallery-dl'||value.chapter_cbz!==true||
    value.offset!==offset||typeof value.has_more!=='boolean'||!Array.isArray(value.entries)||
    value.entries.length>PAGE||value.next_offset!==(value.has_more?offset+PAGE:null))throw Error('Invalid chapter pages');
  const seen=new Set(),indices=new Set();
  for(const row of value.entries){
    if(!Number.isInteger(row?.index)||row.index<=offset||row.index>offset+PAGE||
      !validGalleryIdentity(row.selection_id)||seen.has(row.selection_id)||indices.has(row.index))
      throw Error('Invalid page identity');
    seen.add(row.selection_id);indices.add(row.index);
  }
  return {rows:value.entries,next:value.next_offset};
}
const validTimestamp=value=>Number.isSafeInteger(value)&&value>=0&&value<=253402300799;
export function chapterDay(row){
  return validTimestamp(row.timestamp)?new Date(row.timestamp*1000).toISOString().slice(0,10):'';
}
export function filterChapters(rows,query='',from='',to='',limit=Infinity){
  const needle=query.trim().toLowerCase();
  return rows.filter(row=>{
    if(!row.title.toLowerCase().includes(needle))return false;
    if(!from&&!to)return true;
    const day=chapterDay(row);
    return !!day&&(!from||day>=from)&&(!to||day<=to);
  }).slice(0,limit);
}
export function selectedPageCount(row,state){
  if(!state)return 0;
  return state.all?row.chapter_page_count-state.ids.size:state.ids.size;
}
export function togglePage(state,id,checked){
  const next={all:state?.all??false,ids:new Set(state?.ids??[])};
  if(checked!==next.all)next.ids.add(id);else next.ids.delete(id);
  return next;
}
export function chapterPayload(source,folder,identities,pack){
  return filesJobRequest(source,folder,'best',false,{kind:'manga',extractor:'gallery-dl',chapterCbz:true,galleryItemIds:identities,cbz:pack});
}
/** Directory metadata is never download authority. Resolve actual signed page
 * identities for every chosen chapter before creating the first job. */
export function createChapterPicker({api,initial,source,folder,isCurrent,onChange}){
  const e=(tag,text='',className='')=>Object.assign(document.createElement(tag),{textContent:text,className});
  const btn=text=>Object.assign(e('button',text),{type:'button'});
  const root=e('section','','dl-picker dl-series-picker');
  const advanced=e('details','','dl-options');
  advanced.append(e('summary',t('downloader_bridge','Advanced')));
  const filter=e('input');filter.type='search';filter.placeholder=t('downloader_bridge','Filter loaded titles');filter.setAttribute('aria-label',filter.placeholder);
  const dates=e('fieldset','','dl-advanced-filters');
  dates.append(e('legend',t('downloader_bridge','Publication date (loaded chapters)')));
  const from=e('input'),to=e('input');from.type=to.type='date';
  const fromLabel=e('label');fromLabel.append(e('span',t('downloader_bridge','Published from')),from);
  const toLabel=e('label');toLabel.append(e('span',t('downloader_bridge','Published to')),to);
  dates.append(fromLabel,toLabel);
  const countLimit=e('select');
  for(const [value,label] of [['all',t('downloader_bridge','All available')],...[25,50,100].map(n=>[String(n),localizedNumber(n)])]){
    const option=e('option',label);option.value=value;countLimit.append(option);
  }
  const countLabel=e('label');countLabel.append(e('span',t('downloader_bridge','Maximum visible items')),countLimit);
  const bulk=e('input');bulk.type='checkbox';
  const bulkLabel=e('label','','dl-audio-toggle');bulkLabel.append(bulk,e('span',t('downloader_bridge','Check / uncheck loaded items matching filter')));
  const pack=e('input');pack.type='checkbox';pack.checked=true;
  const packLabel=e('label','','dl-audio-toggle');packLabel.append(pack,e('span',t('downloader_bridge','Pack each selected chapter as a CBZ file')));
  const pageHost=e('div','','dl-series-pages');
  advanced.append(filter,dates,countLabel,bulkLabel,packLabel,pageHost);
  const summary=e('p','','dl-muted');summary.setAttribute('role','status');
  const warning=e('p','','dl-muted');warning.setAttribute('role','status');
  const grid=e('div','','dl-gallery-grid');
  root.append(advanced,summary,warning,grid);
  const first=directoryPage(initial,0);
  const rows=first.rows.slice(),selected=new Map(),cache=new Map(),checks=new Map();
  let next=first.next,loading=false,locked=false,disposed=false,observer=null,opened=null,pageGeneration=0;
  const current=()=>!disposed&&isCurrent();
  const limit=()=>countLimit.value==='all'?Infinity:Number(countLimit.value);
  const filtered=()=>filterChapters(rows,filter.value,from.value,to.value,limit());
  const chosen=()=>rows.filter(row=>selectedPageCount(row,selected.get(row.chapter_source))>0);
  const count=row=>selectedPageCount(row,selected.get(row.chapter_source));
  function valid(){
    const active=chosen();
    return !locked&&active.length>0&&active.length<=MAX_CHAPTERS&&active.every(row=>count(row)<=MAX_GALLERY_SELECTION&&
      (!selected.get(row.chapter_source).all||row.chapter_page_count<=MAX_OFFSET+PAGE));
  }
  function refresh(){
    let chapters=0,pages=0;
    for(const row of chosen()){chapters++;pages+=count(row);}
    summary.textContent=t('downloader_bridge','{chapters} chapters · {pages} pages · Size unknown',{chapters:localizedNumber(chapters),pages:localizedNumber(pages)});
    warning.textContent=chapters>MAX_CHAPTERS||chosen().some(row=>count(row)>MAX_GALLERY_SELECTION||
      (selected.get(row.chapter_source).all&&row.chapter_page_count>MAX_OFFSET+PAGE))
      ?t('downloader_bridge','Select up to {chapters} chapters and {pages} pages per chapter.',{chapters:localizedNumber(MAX_CHAPTERS),pages:localizedNumber(MAX_GALLERY_SELECTION)}):'';
    for(const row of rows){
      const check=checks.get(row.chapter_source);if(!check)continue;
      const n=count(row);check.checked=n===row.chapter_page_count;check.indeterminate=n>0&&n<row.chapter_page_count;
    }
    const matches=filtered();bulk.checked=matches.length>0&&matches.every(row=>count(row)===row.chapter_page_count);
    bulk.indeterminate=matches.some(row=>count(row)>0)&&!bulk.checked;
    dates.hidden=!rows.some(row=>chapterDay(row));
    dates.style.display=dates.hidden?'none':'';
    for(const control of root.querySelectorAll('input,button,select'))control.disabled=locked;
    if(opened){
      const state=selected.get(opened.chapter_source);
      for(const control of pageHost.querySelectorAll('input[data-identity]'))
        control.checked=state?.all?!state.ids.has(control.dataset.identity):!!state?.ids.has(control.dataset.identity);
    }
    onChange();
  }
  function setWhole(row,checked){
    if(checked)selected.set(row.chapter_source,{all:true,ids:new Set()});
    else selected.delete(row.chapter_source);
  }
  function renderGrid(){
    observer?.disconnect();checks.clear();grid.replaceChildren();
    for(const row of filtered()){
      const card=e('div','','dl-series-card');
      const label=e('label','','dl-grid-item');
      const check=e('input');check.type='checkbox';
      check.setAttribute('aria-label',row.title);
      check.addEventListener('change',()=>{setWhole(row,check.checked);refresh();});
      checks.set(row.chapter_source,check);
      const media=e('span','','dl-entry-media');
      media.append(e('span',t('downloader_bridge','Thumbnail unavailable'),'dl-entry-placeholder'));
      const title=e('span',row.title,'dl-entry-caption');
      const date=chapterDay(row)?new Intl.DateTimeFormat(regionalLocale(Intl.DateTimeFormat),{dateStyle:'medium',timeZone:'UTC'}).format(new Date(row.timestamp*1000)):'';
      title.append(e('small',t('downloader_bridge','{count} pages',{count:localizedNumber(row.chapter_page_count)})+(date?' · '+date:'')));
      media.append(title);label.append(check,media);
      const pages=btn(t('downloader_bridge','Pages'));pages.setAttribute('aria-label',t('downloader_bridge','Pages for {name}',{name:row.title}));
      pages.addEventListener('click',()=>{advanced.open=true;void openPages(row);});
      card.append(label,pages);grid.append(card);
    }
    if(!filtered().length)grid.append(e('p',t('downloader_bridge','No entries match the current filter.'),'dl-muted'));
    if(next!==null&&next<=MAX_OFFSET&&filtered().length<limit()){
      const sentinel=e('div','','dl-load-sentinel');
      const more=btn(t('downloader_bridge','Load next batch'));
      more.addEventListener('click',()=>void loadDirectory());sentinel.append(more);grid.append(sentinel);
      if(typeof IntersectionObserver!=='undefined'){
        observer=new IntersectionObserver(entries=>{if(entries.some(x=>x.isIntersecting))void loadDirectory();},{root:grid,rootMargin:'120px'});
        observer.observe(sentinel);
      }
    }
    refresh();
  }
  async function loadDirectory(){
    if(locked||loading||next===null||next>MAX_OFFSET||!current())return;
    loading=true;const offset=next;
    try{
      const result=directoryPage(await api('/media-preview','POST',{url:source,max_entries:PAGE,offset,engine:'gallery-dl',allow_chapter_listing:true}),offset);
      if(!current())return;
      const prior=new Set(rows.map(row=>row.chapter_source));
      if(result.rows.some(row=>prior.has(row.chapter_source)))throw Error();
      rows.push(...result.rows);next=result.next;loading=false;renderGrid();
    }catch{if(current()){observer?.disconnect();warning.textContent=t('downloader_bridge','Could not load more items. Please try again.');}}
    finally{loading=false;}
  }
  filter.addEventListener('input',renderGrid);
  from.addEventListener('change',renderGrid);to.addEventListener('change',renderGrid);
  countLimit.addEventListener('change',renderGrid);
  bulk.addEventListener('change',()=>{for(const row of filtered())setWhole(row,bulk.checked);refresh();});
  pack.addEventListener('change',refresh);
  function cacheFor(row){
    if(!cache.has(row.chapter_source))cache.set(row.chapter_source,{rows:[],next:0,pending:null});
    return cache.get(row.chapter_source);
  }
  async function readNext(row){
    const state=cacheFor(row);
    if(state.pending)return state.pending;
    if(state.next===null)return;
    if(state.next>MAX_OFFSET)throw Error('Chapter preview limit exceeded');
    const offset=state.next;
    state.pending=(async()=>{
      const page=pageMetadata(await api('/media-preview','POST',{url:row.chapter_source,max_entries:PAGE,offset,engine:'gallery-dl'}),offset);
      if(!current())throw Error('Source changed');
      const previous=new Set(state.rows.map(item=>item.selection_id));
      if(page.rows.some(item=>previous.has(item.selection_id)))throw Error('Duplicate chapter pages');
      state.rows.push(...page.rows);state.next=page.next;
    })();
    try{await state.pending;}finally{state.pending=null;}
  }
  function renderPages(row){
    const state=cacheFor(row);pageHost.replaceChildren(e('h4',row.title));
    const list=e('div','','dl-series-page-list');
    for(const page of state.rows){
      const label=e('label','','dl-audio-toggle');
      const check=e('input');check.type='checkbox';check.dataset.identity=page.selection_id;
      check.addEventListener('change',()=>{
        const nextState=togglePage(selected.get(row.chapter_source),page.selection_id,check.checked);
        if(selectedPageCount(row,nextState)>0)selected.set(row.chapter_source,nextState);else selected.delete(row.chapter_source);
        refresh();
      });
      label.append(check,e('span',t('downloader_bridge','Page {number}',{number:localizedNumber(page.index)})));list.append(label);
    }
    pageHost.append(list);
    if(state.next!==null&&state.next<=MAX_OFFSET){
      const more=btn(t('downloader_bridge','Load next batch'));
      more.addEventListener('click',()=>void loadPages(row));pageHost.append(more);
    }
    if(!state.rows.length&&state.next===null)pageHost.append(e('p',t('downloader_bridge','No selectable pages were reported.')));
    refresh();
  }
  async function loadPages(row){
    const token=++pageGeneration;
    pageHost.append(e('p',t('downloader_bridge','Loading additional entries…')));
    try{await readNext(row);if(current()&&token===pageGeneration)renderPages(row);}
    catch{if(current()&&token===pageGeneration){renderPages(row);pageHost.append(e('p',t('downloader_bridge','Could not load more items. Please try again.')));}}
  }
  async function openPages(row){
    opened=row;++pageGeneration;
    renderPages(row);
    if(!cacheFor(row).rows.length&&cacheFor(row).next!==null)await loadPages(row);
  }
  async function resolveJobs(){
    const active=chosen();
    if(!active.length||active.length>MAX_CHAPTERS||active.some(row=>count(row)>MAX_GALLERY_SELECTION))throw Error('Invalid batch');
    const jobs=[];
    for(const row of active){
      if(!current())throw Error('Source changed');
      const selection=selected.get(row.chapter_source);
      let identities;
      if(selection.all){
        const state=cacheFor(row);
        while(state.next!==null)await readNext(row);
        if(state.rows.length!==row.chapter_page_count||[...selection.ids].some(id=>!state.rows.some(page=>page.selection_id===id)))
          throw Error('Chapter page count changed');
        identities=state.rows.filter(page=>!selection.ids.has(page.selection_id)).map(page=>page.selection_id);
      }else identities=[...selection.ids];
      jobs.push({source:row.chapter_source,body:chapterPayload(row.chapter_source,folder,identities,pack.checked)});
    }
    return jobs;
  }
  renderGrid();
  return {root,canSubmit:valid,resolveJobs,lock(value){locked=value;refresh();},confirm(chapter){selected.delete(chapter);refresh();},dispose(){disposed=true;observer?.disconnect();}};
}
