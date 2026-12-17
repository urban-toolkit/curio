declare const require: (path: string) => any;
/** Extends the prototype SVG editor using Stewards' ring-preserving drag and Phase 1 snapshot history. */
import type {Annotation,Draft,Geometry,Point,Tile,StudioConfig} from './types';
import {coordinateKey} from '../sidewalkDrawing';
const {pointInPolygon} = require('../streetViewImages');
export const clone=<T,>(value:T):T=>JSON.parse(JSON.stringify(value));
/** Copy editable state, sharing immutable imagery, masks, originals and candidates. */
export function cloneWorkspace(config:StudioConfig):StudioConfig{
 return {...config,settings:config.settings?{...config.settings}:undefined,selectedCandidateIds:config.selectedCandidateIds?.slice(),drafts:config.drafts?clone(config.drafts):undefined,
  ...(config.dataset?{dataset:{...config.dataset,tiles:config.dataset.tiles.map(tile=>({...tile,review:clone(tile.review)}))}}:{})};
}
export function rings(g:Geometry):Array<{part:number;ring:number;points:Point[]}>{
 const parts=g.type==='Polygon'?[g.coordinates]:g.coordinates;
 return parts.flatMap((part:Point[][],p:number)=>part.map((points:Point[],r:number)=>({part:p,ring:r,points})));
}
export function editRing(g:Geometry,part:number,ring:number,edit:(points:Point[])=>Point[]):Geometry{
 const next=clone(g);const target=next.type==='Polygon'?next.coordinates:next.coordinates[part];target[ring]=edit(target[ring]);return next;
}
export function moveVertex(g:Geometry,part:number,ring:number,index:number,point:Point):Geometry{
 return editRing(g,part,ring,points=>{const result=points.map(p=>[...p] as Point);result[index]=point;if(index===0)result[result.length-1]=[...point];return result;});
}
export function addVertex(g:Geometry,part:number,ring:number,index:number,point:Point):Geometry{return editRing(g,part,ring,points=>[...points.slice(0,index+1),point,...points.slice(index+1)]);}
export function removeVertex(g:Geometry,part:number,ring:number,index:number):Geometry{
 return editRing(g,part,ring,points=>{if(points.length<=4)throw Error('A ring needs at least three distinct vertices. Delete the polygon instead.');const result=points.slice(0,-1).filter((_,i)=>i!==index);return [...result,result[0]];});
}
export interface VertexSelection {id:string;part:number;ring:number;index:number;}
export const vertexKey=(v:VertexSelection)=>`${v.id}:${v.part}:${v.ring}:${v.index}`;
/** Co-located ring vertices are one visible node, including redundant closing-point copies in older drafts. */
function connectedVertices(annotations:Annotation[],vertices:VertexSelection[]):VertexSelection[]{
 return annotations.flatMap(annotation=>{
  const all=rings(annotation.geometry);
  const chosen=new Set(vertices.filter(v=>v.id===annotation.annotationId).flatMap(v=>{
   const point=all.find(r=>r.part===v.part&&r.ring===v.ring)?.points[v.index];return point?[coordinateKey(point)]:[];
  }));
  return all.flatMap(r=>r.points.slice(0,-1).flatMap((p,index)=>chosen.has(coordinateKey(p))?[{id:annotation.annotationId,part:r.part,ring:r.ring,index}]:[]));
 });
}
export function removeSelectedVertices(annotations:Annotation[],vertices:VertexSelection[]):Annotation[]{
 const unique=connectedVertices(annotations,vertices);
 return annotations.map(annotation=>{
  let geometry=annotation.geometry;
  for(const v of unique.filter(v=>v.id===annotation.annotationId).sort((a,b)=>b.index-a.index))geometry=removeVertex(geometry,v.part,v.ring,v.index);
  return {...annotation,geometry};
 });
}
/** Apply one delta to the selected vertices; rebuild their incident edges from the same geometry. */
export function moveSelectedVertices(annotations:Annotation[],vertices:VertexSelection[],delta:Point,bounds:number[]):Annotation[]{
 const unique=connectedVertices(annotations,vertices);
 const positions=unique.flatMap(v=>{
  const annotation=annotations.find(a=>a.annotationId===v.id);
  const point=annotation&&rings(annotation.geometry).find(r=>r.part===v.part&&r.ring===v.ring)?.points[v.index];
  return point?[point]:[];
 });
 if(!positions.length)return annotations;
 const [w,s,e,n]=bounds;
 const dx=Math.max(w-Math.min(...positions.map(p=>p[0])),Math.min(e-Math.max(...positions.map(p=>p[0])),delta[0]));
 const dy=Math.max(s-Math.min(...positions.map(p=>p[1])),Math.min(n-Math.max(...positions.map(p=>p[1])),delta[1]));
 return annotations.map(annotation=>{
  let geometry=annotation.geometry;
  for(const v of unique.filter(v=>v.id===annotation.annotationId)){
   const point=rings(annotation.geometry).find(r=>r.part===v.part&&r.ring===v.ring)?.points[v.index];
   if(point)geometry=moveVertex(geometry,v.part,v.ring,v.index,[point[0]+dx,point[1]+dy]);
  }
  return {...annotation,geometry};
 });
}
const ordered=(value:any):any=>Array.isArray(value)?value.map(ordered):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(key=>[key,ordered(value[key])])):value;
export function reviewSignature(review:Tile['review']):string{return JSON.stringify({annotations:ordered(review.annotations),selected:review.selected,decision:review.decision,labelRule:review.labelRule});}
/** Older saved drafts used insertion order; server JSON ordering is not an edit. */
export function reviewMatchesSignature(review:Tile['review'],signature:string):boolean{try{return reviewSignature(review)===reviewSignature(JSON.parse(signature));}catch{return false;}}
export function reviewDirty(tile:Tile,draft?:Draft):boolean{
 if(draft?.savedReview!==undefined)return !reviewMatchesSignature(tile.review,draft.savedReview);
 try{return JSON.stringify(ordered(JSON.parse(draft?.savedAnnotations??'[]')))!==JSON.stringify(ordered(tile.review.annotations));}catch{return true;}
}
export function updateReview(config:StudioConfig,tileId:string,changes:Partial<Tile['review']>):StudioConfig{
 const next=cloneWorkspace(config);const tile=next.dataset!.tiles.find(t=>t.tileId===tileId)!;
 const draft=next.drafts?.[tileId]||{past:[],future:[],savedAnnotations:JSON.stringify(tile.review.annotations),savedReview:reviewSignature(tile.review)};
 next.drafts={...next.drafts,[tileId]:{...draft,savedReview:draft.savedReview??reviewSignature(tile.review)}};
 tile.review={...tile.review,...changes};return next;
}
export function commitAnnotations(config:StudioConfig,tileId:string,annotations:Annotation[]):StudioConfig{
 const next=cloneWorkspace(config);const tile=next.dataset!.tiles.find(t=>t.tileId===tileId)!;
 const draft=next.drafts?.[tileId]||{past:[],future:[],savedAnnotations:JSON.stringify(tile.review.annotations),savedReview:reviewSignature(tile.review)};
 next.drafts={...next.drafts,[tileId]:{...draft,past:[...draft.past,clone(tile.review.annotations)].slice(-50),future:[]}};
 tile.review.annotations=annotations;tile.review.decision='corrected';next.revision=(next.revision||0)+1;return next;
}
export function history(config:StudioConfig,tileId:string,direction:'undo'|'redo'):StudioConfig{
 const next=cloneWorkspace(config);const tile=next.dataset!.tiles.find(t=>t.tileId===tileId)!;const draft=next.drafts?.[tileId];if(!draft)return config;
 if(direction==='undo'){const previous=draft.past.pop();if(!previous)return config;draft.future.push(clone(tile.review.annotations));tile.review.annotations=previous;}
 else {const future=draft.future.pop();if(!future)return config;draft.past.push(clone(tile.review.annotations));tile.review.annotations=future;}
 tile.review.decision='corrected';next.revision=(next.revision||0)+1;return next;
}
function cross(a:Point,b:Point,c:Point){return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);}
export function geometryIssue(tile:Tile):string|null{
 const [w,s,e,n]=tile.grid.bounds;
 for(const annotation of tile.review.annotations){
  const all=rings(annotation.geometry);
  for(const ring of all){const pts=ring.points;if(pts.length<4||JSON.stringify(pts[0])!==JSON.stringify(pts.at(-1)))return 'Polygon rings must be closed.';
   if(new Set(pts.slice(0,-1).map(p=>p.join(','))).size<3)return 'A polygon ring needs three distinct vertices.';
   if(pts.some(p=>!p.every(Number.isFinite)||p[0]<w||p[0]>e||p[1]<s||p[1]>n))return 'Geometry is outside the tile.';
   const area=pts.slice(1).reduce((sum,p,i)=>sum+pts[i][0]*p[1]-p[0]*pts[i][1],0);if(Math.abs(area)<1e-12)return 'Polygon ring has zero area.';
   for(let i=0;i<pts.length-1;i++)for(let j=i+2;j<pts.length-1;j++){
    if(i===0&&j===pts.length-2)continue;
    if(cross(pts[i],pts[i+1],pts[j])*cross(pts[i],pts[i+1],pts[j+1])<0&&cross(pts[j],pts[j+1],pts[i])*cross(pts[j],pts[j+1],pts[i+1])<0)return 'Polygon ring intersects itself.';
   }
  }
  for(const hole of all.filter(r=>r.ring>0)){const outer=all.find(r=>r.part===hole.part&&r.ring===0)!;
   if(!pointInPolygon(hole.points[0],{type:'Polygon',coordinates:[outer.points]} as any))return 'A hole must stay inside its polygon.';
  }
 }
 return null;
}
export function geometryPath(g:Geometry,bounds:number[]):string{
 const [w,s,e,n]=bounds;return rings(g).map(({points})=>points.map((p,i)=>`${i?'L':'M'}${(p[0]-w)/(e-w)*1000},${(n-p[1])/(n-s)*1000}`).join(' ')+'Z').join(' ');
}
