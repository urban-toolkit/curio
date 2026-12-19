import React from 'react';
import {ui} from './ui';
export type StudioWarning={tileId:string;reason:string;kind:'skipped'|'unsaved'};

/** One location for the latest action, training guidance and unresolved tile warnings. */
export function StudioFeedback({message,error,waiting,saving,opening,dirty,legacy,warnings}:{message:string;error:boolean;waiting:string;saving:boolean;opening:boolean;dirty:boolean;legacy?:boolean;warnings:StudioWarning[]}){
 const primary=saving?'Saving polygons…':opening?'Opening Gallery suggestions…':message||waiting||(dirty?'Save polygons to use them for training.':'Training uses saved polygons.');
 const primaryError=error&&!saving&&!opening;
 const tiles=new Map<string,StudioWarning>();
 for(const warning of warnings)if(!tiles.has(warning.tileId))tiles.set(warning.tileId,warning);
 return <div aria-label="Training feedback" data-testid="studio-feedback" style={{display:'grid',gap:5,minWidth:0}}>
  <p role={primaryError?'alert':'status'} aria-live="polite" style={primaryError?ui.error:ui.status}>{primary}</p>
  <p style={ui.helper}>{legacy?'Legacy full-tile background will become explicit polygons on Save polygons.':'Unmarked areas are ignored.'}</p>
  {waiting&&waiting!==primary&&!primaryError&&<p role="note" style={ui.helper}>{waiting}</p>}
  {[...tiles.values()].map(warning=><p key={warning.tileId} role="note" style={{...ui.helper,color:'var(--curio-warning-text)',overflowWrap:'anywhere'}}>Tile {warning.tileId} {warning.kind==='skipped'?'skipped':'remains unsaved'}: {warning.reason==='Polygon ring intersects itself.'?'a polygon crosses itself.':warning.reason}</p>)}
 </div>;
}
