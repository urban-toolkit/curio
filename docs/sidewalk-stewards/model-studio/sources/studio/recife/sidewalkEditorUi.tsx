import React from 'react';
import {faCircleInfo} from '@fortawesome/free-solid-svg-icons/faCircleInfo';
import {faCopy} from '@fortawesome/free-solid-svg-icons/faCopy';
import {faXmark} from '@fortawesome/free-solid-svg-icons/faXmark';
import type {TileDirection} from './tileNeighbors';
import {nodeUiStyles as S} from '../shared/nodeUiStyles';

/** Shared presentation lifted from Sidewalk Tile Edit; both editors render this code. */
type EditToolIconName = 'draw' | 'move' | 'delete' | 'undo' | 'redo' | 'inspect';

/** Use the same Font Awesome icon definitions as Curio's Details and Copy buttons. */
export function CurioUtilityIcon({ name }: { name: 'circle-info' | 'copy' | 'close' }) {
  const icon = name === 'circle-info' ? faCircleInfo : name === 'copy' ? faCopy : faXmark;
  const paths = icon.icon[4];
  return <svg aria-hidden="true" data-icon={icon.iconName}
    viewBox={`0 0 ${icon.icon[0]} ${icon.icon[1]}`} width="1em" height="1em" fill="currentColor">
    {Array.isArray(paths) ? paths.map((path, index) => <path key={index} d={path} />) : <path d={paths} />}
  </svg>;
}

/** Compact icon-only Copy control shared by data sources and model details. */
export function CurioCopyButton({label,style,disabled,...props}:Omit<React.ButtonHTMLAttributes<HTMLButtonElement>,'children'>&{label:string}) {
 return <button type="button" {...props} aria-label={label} title={label} disabled={disabled}
  style={{width:26,height:26,padding:0,display:'grid',placeItems:'center',cursor:'pointer',
   border:'1px solid var(--curio-border)',borderRadius:'var(--curio-radius-sm)',
   background:'var(--curio-card-bg)',color:'var(--curio-text-secondary)',fontSize:'var(--curio-font-size-sm)',lineHeight:1,
   ...style,...(disabled?{cursor:'default',opacity:.5}:{})}}><CurioUtilityIcon name="copy"/></button>;
}

/** One centered chevron geometry for every direction, independent of font metrics. */
export function TileNavigationChevron({ direction }: { direction: TileDirection }) {
  const rotation = { north: '180deg', south: '0deg', east: '-90deg', west: '90deg' }[direction];
  return <svg aria-hidden="true" data-tile-chevron={direction} viewBox="0 0 24 24"
    width="20" height="20" fill="none" style={{ display: 'block', transform: `rotate(${rotation})` }}>
    <path d="M6 9l6 6 6-6" stroke="currentColor" strokeWidth="2.5"
      strokeLinecap="round" strokeLinejoin="round" />
  </svg>;
}

export function EditToolIcon({ name }: { name: EditToolIconName }) {
  const common = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };
  if (name === 'draw') return <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24" {...common}><path d="M4 19 12 12 20 4" /><circle cx="4" cy="19" r="2" fill="currentColor" /><circle cx="12" cy="12" r="2" fill="currentColor" /><circle cx="20" cy="4" r="2" fill="currentColor" /></svg>;
  if (name === 'move') return <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24" {...common}><path d="M12 2v20M2 12h20m-10-10-3 3m3-3 3 3m-3 17-3-3m3 3 3-3M2 12l3-3m-3 3 3 3m17-3-3-3m3 3-3 3" /></svg>;
  if (name === 'delete') return <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24" {...common}><path d="M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 4v5m4-5v5" /></svg>;
  if (name === 'inspect') return <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24" {...common}><circle cx="12" cy="12" r="7" /><circle cx="12" cy="12" r="2" fill="currentColor" /><path d="M12 2v3m0 14v3M2 12h3m14 0h3" /></svg>;
  if (name === 'undo') return <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24" {...common}><path d="m9 7-5 5 5 5M4 12h9a6 6 0 0 1 6 6" /></svg>;
  return <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24" {...common}><path d="m15 7 5 5-5 5m5-5h-9a6 6 0 0 0-6 6" /></svg>;
}
