import React from 'react';
import {ui,Button,ModelDetailsLink,DisclosureSummary,modelPanelBodyStyle,modelActionButtonStyle} from './ui';
import {CurioCopyButton} from '../sidewalkEditorUi';

export function ModelDetailsBox({value,label}:{value:any;label:string}){
 const text=JSON.stringify(value??{},null,2);
 const [copy,setCopy]=React.useState('');
 React.useEffect(()=>setCopy(''),[text]);
 return <div role="region" aria-label={label} style={{background:'var(--curio-surface-muted)',border:'1px solid var(--curio-border)',borderRadius:'var(--curio-radius-sm)',padding:10,marginTop:8,minWidth:0,maxWidth:'100%',boxSizing:'border-box'}}>
  <div style={{...ui.row,justifyContent:'flex-end'}}><CurioCopyButton label="Copy model details" disabled={!navigator.clipboard?.writeText} onClick={()=>void navigator.clipboard.writeText(text).then(()=>setCopy('Copied')).catch(()=>setCopy('Copy unavailable in this browser'))}/></div>
  {copy&&<p role="status" style={{...ui.helper,textAlign:'right'}}>{copy}</p>}
  <pre className="nodrag nopan nowheel" style={{margin:'8px 0 0',whiteSpace:'pre-wrap',overflowWrap:'anywhere',fontFamily:'var(--curio-font-mono, monospace)',fontSize:'var(--curio-font-size-xs)',color:'var(--curio-text-primary)',maxHeight:320,overflow:'auto'}}>{text}</pre>
 </div>;
}

function EntryTime({entry}:{entry:any}){
 const value=entry.origin==='imported'?entry.addedAt:entry.finishedAt||entry.details?.createdAt||entry.startedAt;
 const date=value?new Date(value):null;
 if(!date||!Number.isFinite(date.getTime()))return <p style={ui.helper}>Time unavailable</p>;
 const label=entry.origin==='imported'?'Added to Studio':entry.status==='done'?'Completed':entry.finishedAt?'Ended':'Started';
 return <p style={ui.helper}>{label} · <time dateTime={date.toISOString()} title={date.toISOString()}>{new Intl.DateTimeFormat(undefined,{year:'numeric',month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'}).format(date)}</time></p>;
}

export function TrainingHistory({history,busy,action,register,report}:{history:any;busy:boolean;action:(body:any)=>Promise<void>;register:(entry:any)=>Promise<void>;report:(text:string,error?:boolean)=>void}){
 const [historyOpen,setHistoryOpen]=React.useState(false);
 const [changing,setChanging]=React.useState(false);const activationLock=React.useRef(false);
 const toggleModel=async(entry:any)=>{
  if(activationLock.current||busy)return;
  activationLock.current=true;setChanging(true);
  try{await action({action:history.activeId===entry.id?'deactivate':'activate',entryId:entry.id});}
  finally{activationLock.current=false;setChanging(false);}
 };
 const [expanded,setExpanded]=React.useState<string|null>(null);
 const [editing,setEditing]=React.useState<{id:string;name:string}|null>(null);
 const [saving,setSaving]=React.useState(false);const renameLock=React.useRef(false);const cancelRename=React.useRef(false);const titleInput=React.useRef<HTMLInputElement>(null);
 const wrap=(fn:()=>Promise<any>)=>void fn().catch(e=>report(String(e),true));
 const rename=async()=>{
  if(!editing||renameLock.current||busy)return;
  const name=editing.name.trim();if(!name)throw Error('Enter a model name.');
  if(name===history.entries.find((entry:any)=>entry.id===editing.id)?.name){setEditing(null);return;}
  renameLock.current=true;setSaving(true);
  try{await action({action:'rename',entryId:editing.id,name});setEditing(null);}catch(error){titleInput.current?.focus();throw error;}finally{renameLock.current=false;setSaving(false);}
 };
 return <details open={historyOpen} onToggle={event=>setHistoryOpen(event.currentTarget.open)} style={{...ui.panel,padding:0,minWidth:0,boxSizing:'border-box'}} data-testid="training-history">
  <DisclosureSummary icon="history" title={`Training history · ${history.entries.length}`} open={historyOpen}/>
  {history.entries.map((entry:any)=><div key={entry.id} data-history-entry={entry.id} style={modelPanelBodyStyle}>
   <div style={{...ui.row,justifyContent:'space-between',alignItems:'flex-start',minWidth:0}}>
    <div data-history-title="true" style={{display:'flex',alignItems:'baseline',flexWrap:'wrap',gap:4,flex:'1 1 180px',minWidth:0,fontWeight:600}}>
     {editing&&editing.id===entry.id?<input ref={titleInput} aria-label="Model name" autoFocus className="nodrag nopan nowheel" value={editing.name} maxLength={120} disabled={saving} style={{...ui.input,flex:'1 1 180px',width:'100%',fontFamily:'inherit',fontSize:'inherit',fontWeight:'inherit'}} onFocus={event=>event.currentTarget.select()} onChange={event=>setEditing({id:entry.id,name:event.target.value})} onBlur={()=>{if(!cancelRename.current)wrap(rename);}} onKeyDown={event=>{event.stopPropagation();if(event.key==='Enter'){event.preventDefault();wrap(rename);}else if(event.key==='Escape'&&!renameLock.current){event.preventDefault();cancelRename.current=true;setEditing(null);}}}/>:<strong role="button" tabIndex={busy||saving?-1:0} aria-label={`Rename ${entry.name}`} aria-disabled={busy||saving} title="Double-click to rename model" className="nodrag nopan" onDoubleClick={event=>{event.stopPropagation();if(!busy&&!saving){cancelRename.current=false;setEditing({id:entry.id,name:entry.name});}}} onKeyDown={event=>{if(['Enter','F2',' '].includes(event.key)){event.preventDefault();event.stopPropagation();if(!busy&&!saving){cancelRename.current=false;setEditing({id:entry.id,name:entry.name});}}}} style={{cursor:'text',minWidth:0,overflowWrap:'anywhere',fontWeight:600}}>{entry.name}</strong>}
     <span style={{overflowWrap:'anywhere'}}>· {entry.version?.slice(0,12)||entry.id.slice(0,12)}</span>
    </div>
    <Button aria-pressed={history.activeId===entry.id} aria-label={`${history.activeId===entry.id?'Deactivate':'Activate'} ${entry.name}`} title={history.activeId===entry.id?'Click to deactivate this model':'Click to activate this model'} disabled={busy||saving||changing||history.activeId!==entry.id&&!entry.canInfer} onClick={()=>wrap(()=>toggleModel(entry))} style={{...modelActionButtonStyle,maxWidth:'100%',...(history.activeId===entry.id?{color:'var(--curio-success-text)',background:'var(--curio-success-bg)'}:{})}}>{history.activeId===entry.id?'Active model':'Activate model'}</Button>
   </div>
   <EntryTime entry={entry}/>
   <p style={{...ui.helper,overflowWrap:'anywhere'}}>{entry.origin==='imported'?'Loaded from Model Catalog':`Run ${entry.runId?.slice(0,12)} · ${entry.mode==='fine-tune'?'Fine-tuned':'New model'}`} · {entry.status} · {entry.reviewedTileCount??'—'} reviewed tiles{entry.parentModelId?` · Parent ${history.entries.find((m:any)=>m.modelId===entry.parentModelId)?.name||entry.parentModelId}`:''}</p>
   {entry.error&&<p role="alert" style={ui.error}>{entry.error}</p>}
   <div style={{...ui.row,marginTop:5}}>
    <ModelDetailsLink aria-expanded={expanded===entry.id} onClick={()=>setExpanded(expanded===entry.id?null:entry.id)}/>

    {entry.origin==='local'&&entry.status==='done'&&<Button style={modelActionButtonStyle} disabled={busy||saving||!!entry.packageId} onClick={()=>wrap(()=>register(entry))}>Save to Model Catalog</Button>}
   </div>
   {expanded===entry.id&&<ModelDetailsBox label={`${entry.name} model details`} value={{runId:entry.runId,...(entry.details||entry)}}/>}
  </div>)}
 </details>;
}
