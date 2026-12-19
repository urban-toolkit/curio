import type {StudioWarning} from './StudioFeedback';
import type {Candidate,Dataset,StudioConfig,Tile} from './types';
import {clone,geometryIssue,reviewDirty} from './polygonEditing';

/** Keep explicit batch saving usable when one tile still needs correction. */
export function polygonSavePlan(cfg:StudioConfig){
 const requested=cfg.dataset?.tiles.filter(tile=>tile.tileId===cfg.activeTileId||reviewDirty(tile,cfg.drafts?.[tile.tileId]))||[];
 const blocked=requested.filter(tile=>geometryIssue(tile));
 const tiles=requested.filter(tile=>!geometryIssue(tile));
 const note=blocked.map(tile=>`Tile ${tile.tileId} remains unsaved: ${geometryIssue(tile)}`).join(' ');
 return {tiles,note,issue:tiles.length?'':note||'Select a tile before saving polygons.'};
}

/** Training sees acknowledged labels, never an in-progress working polygon. */
export function savedTrainingDataset(cfg:StudioConfig):Dataset|undefined{
 if(!cfg.dataset)return;
 return {...cfg.dataset,tiles:cfg.dataset.tiles.map(tile=>{
  const draft=cfg.drafts?.[tile.tileId];
  if(!draft)return tile;
  if(draft.savedReview!==undefined){
   try{return {...tile,review:JSON.parse(draft.savedReview)};}catch{/* An unreadable baseline is not training evidence. */}
  }else if(draft.savedAnnotations!==undefined){
   try{return {...tile,review:{...tile.review,annotations:JSON.parse(draft.savedAnnotations)}};}catch{/* Keep the working geometry out of training. */}
  }
  return {...tile,review:{...tile.review,annotations:[],selected:false,decision:'pending',labelRule:'positive-only'}};
 })};
}

export function candidateIssue(tile:Tile,candidate:Candidate):string|null{
 const geometries=candidate.geometries??(candidate.geometry?[candidate.geometry]:[]);
 if(!geometries.length||geometries.some(g=>!g.coordinates?.length))return 'No polygons to send';
 try{return geometryIssue({...tile,review:{...tile.review,annotations:geometries.map((geometry,index)=>({annotationId:String(index),classId:1 as const,geometry}))}});}
 catch{return 'Invalid polygon geometry';}
}

/** A blocked draft stays editable; other selected tiles can still be opened. */
export function gallerySelectionPlan(incoming:Dataset,current:Dataset,candidateIds:string[]){
 const candidates=new Map(incoming.tiles.flatMap(tile=>tile.suggestions.map(candidate=>[candidate.suggestionId,{tile,candidate}] as const)));
 const ids:string[]=[];const warnings=new Set<string>();const warningDetails:StudioWarning[]=[];
 for(const id of candidateIds){
  const item=candidates.get(id);if(!item)throw Error('A selected candidate is no longer available. Select it again.');
  const target=current.tiles.find(tile=>tile.tileId===item.tile.tileId);
  const blocked=target&&geometryIssue(target);
  const problem=blocked||candidateIssue(item.tile,item.candidate);
  if(problem){warningDetails.push({tileId:item.tile.tileId,reason:problem,kind:'skipped'});warnings.add(`Tile ${item.tile.tileId}: ${problem}${blocked?' Fix that draft before adding more polygons.':''}`);continue;}
  ids.push(id);
 }
 const affected=new Set(ids.map(id=>candidates.get(id)!.tile.tileId));
 const reviews=Object.fromEntries(current.tiles.filter(tile=>affected.has(tile.tileId)).map(tile=>[tile.tileId,clone(tile.review)]));
 const note=[...warnings].join(' ');
 if(!ids.length)throw Error(note||'Select a candidate containing polygons.');
 return {ids,affected,reviews,note,warnings:warningDetails};
}
