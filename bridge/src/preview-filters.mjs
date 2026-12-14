/** One date/filter contract for native collection pickers. Source indices and identities never change. */
export const validTimestamp=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=253402300799;
export function previewDay(row){
  if(typeof row.upload_date==='string'&&/^\d{8}$/.test(row.upload_date)){
    const value=row.upload_date.slice(0,4)+'-'+row.upload_date.slice(4,6)+'-'+row.upload_date.slice(6,8);
    const date=new Date(value+'T00:00:00Z');
    if(Number.isFinite(date.getTime())&&date.toISOString().slice(0,10)===value)return value;
  }
  return validTimestamp(row.timestamp)?new Date(row.timestamp*1000).toISOString().slice(0,10):'';
}
export function filterLoadedRows(rows,query='',from='',to='',limit=Infinity,{newestFirst=false}={}){
  const needle=query.trim().toLowerCase();
  const matches=rows.filter(row=>{
    if(!row.title.toLowerCase().includes(needle))return false;
    if(!from&&!to)return true;
    const day=previewDay(row);
    return !!day&&(!from||day>=from)&&(!to||day<=to);
  });
  // Only presentation order changes. Unknown dates remain in their original
  // positions relative to each other, after dated items. Unseen rows are unknown.
  if(newestFirst)matches.sort((a,b)=>{
    const ad=previewDay(a),bd=previewDay(b);
    if(ad!==bd)return ad<bd?1:-1;
    return validTimestamp(a.timestamp)&&validTimestamp(b.timestamp)?b.timestamp-a.timestamp:0;
  });
  return matches.slice(0,limit);
}
