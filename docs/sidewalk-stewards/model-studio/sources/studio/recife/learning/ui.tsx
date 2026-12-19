import React from 'react';
import {EditToolIcon,CurioUtilityIcon,TileNavigationChevron} from '../sidewalkEditorUi';
import {faGear} from '@fortawesome/free-solid-svg-icons/faGear';
import {faClockRotateLeft} from '@fortawesome/free-solid-svg-icons/faClockRotateLeft';
import {faFloppyDisk} from '@fortawesome/free-solid-svg-icons/faFloppyDisk';
export {sidewalkNodeStyles as ui} from '../sidewalkNodeStyles';
import {sidewalkNodeStyles as S} from '../sidewalkNodeStyles';
type IconName='inspect'|'draw'|'move'|'delete'|'undo'|'redo'|'info'|'north'|'south'|'west'|'east'|'settings'|'save'|'history';
export function Icon({name}:{name:IconName}){
 if(name==='draw')return <svg aria-hidden="true" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round"><polygon points="8,1 14,5 14,11 8,15 2,11 2,5"/>{[[8,1],[14,5],[14,11],[8,15],[2,11],[2,5]].map(([cx,cy])=><circle key={`${cx}:${cy}`} cx={cx} cy={cy} r="1.5" fill="currentColor" stroke="none"/>)}</svg>;
 if(name==='inspect'||name==='move'||name==='delete'||name==='undo'||name==='redo')return <EditToolIcon name={name}/>;
 if(name==='info')return <CurioUtilityIcon name="circle-info"/>;
 if(name==='north'||name==='south'||name==='west'||name==='east')return <TileNavigationChevron direction={name}/>;
 const i=name==='settings'?faGear:name==='history'?faClockRotateLeft:faFloppyDisk;const d=i.icon[4];
 return <svg aria-hidden="true" data-icon={i.iconName} viewBox={`0 0 ${i.icon[0]} ${i.icon[1]}`} width="16" height="16" fill="currentColor" style={{flex:'none'}}>{(Array.isArray(d)?d:[d]).map((path,n)=><path key={n} d={path}/>)}</svg>;
}
export const buttonStyle:React.CSSProperties={...S.button,borderRadius:'var(--curio-radius-sm)',display:'inline-flex',gap:5,alignItems:'center',justifyContent:'center',minHeight:32};
export function Button({primary,selected,danger,style,...props}:React.ButtonHTMLAttributes<HTMLButtonElement>&{primary?:boolean;selected?:boolean;danger?:boolean}){
 const resolved:React.CSSProperties={...buttonStyle,...(primary?{...S.primaryButton,borderRadius:'var(--curio-radius-sm)'}:{}),...(selected?{background:'var(--curio-accent-sky-bg)',borderColor:'var(--curio-accent-sky-fg)',color:'var(--curio-accent-sky-fg)'}:{}),...(danger?{background:'var(--curio-danger-bg)',borderColor:'var(--curio-danger-border)',color:'var(--curio-danger-text)'}:{}),...style,...(props.disabled?S.disabledButton:{})};
 // Keep one border property so reenabling a control does not clear its border color.
 if(resolved.borderColor){resolved.border=`1px solid ${resolved.borderColor}`;delete resolved.borderColor;}
 return <button type="button" {...props} style={resolved}/>;
}

/** Same bold text treatment as the catalog cards' details link. */
export function ModelDetailsLink(props:React.ButtonHTMLAttributes<HTMLButtonElement>){
 return <button type="button" {...props} style={{border:0,background:'none',padding:0,fontFamily:'inherit',fontSize:11,fontWeight:600,lineHeight:1.2,color:'var(--curio-text-primary)',cursor:'pointer',whiteSpace:'nowrap'}} onMouseEnter={event=>{event.currentTarget.style.textDecoration='underline';}} onMouseLeave={event=>{event.currentTarget.style.textDecoration='none';}}>View details</button>;
}

/** Both Studio disclosures use the same Curio header and chevron. */
export function DisclosureSummary({icon,title,open,controls,label}:{icon:'settings'|'history';title:string;open:boolean;controls?:string;label?:string}){
 return <summary aria-label={label||title} aria-controls={controls} style={{...S.secondaryButton,display:'flex',justifyContent:'flex-start',gap:7,listStyle:'none',minHeight:34,padding:'6px 10px',cursor:'pointer'}}>
  <Icon name={icon}/>{title}<span aria-hidden="true" style={{marginLeft:'auto',display:'inline-flex',transform:open?'rotate(180deg)':undefined}}><TileNavigationChevron direction="south"/></span>
 </summary>;
}

/** White content surface shared by Model settings and Training history. */
export const modelPanelBodyStyle:React.CSSProperties={padding:12,borderTop:'1px solid var(--curio-border)',background:'var(--curio-card-bg)',minWidth:0};

/** Shared dimensions for rectangular model actions. */
export const modelActionButtonStyle:React.CSSProperties={...S.secondaryButton,boxSizing:'border-box',width:160,minHeight:32,height:32,padding:'4px 12px',fontSize:'var(--curio-font-size-xs)',lineHeight:'20px',flexShrink:0};
