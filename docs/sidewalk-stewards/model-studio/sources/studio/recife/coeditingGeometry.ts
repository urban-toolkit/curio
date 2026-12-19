/** Bounded, read-only spatial association of committed sidewalk polygons and lines. */
export type CoeditingFeature={type:'Feature';properties:Record<string,any>;geometry:any;[key:string]:any};
export type CoeditingCollection={type:'FeatureCollection';features:CoeditingFeature[];[key:string]:any};
export interface CoeditingOptions {pcpNodeId?:string;mapNodeId?:string;polygonLayer?:string;networkLayer?:string;idKey?:string;toleranceMetres?:number;}
export const EMPTY_COLLECTION:CoeditingCollection={type:'FeatureCollection',features:[]};
const requireValue=(ok:unknown,message:string)=>{if(!ok)throw Error(message);};
export const coeditingNames=(options:CoeditingOptions={})=>({polygons:options.polygonLayer||'sidewalk_polygons',network:options.networkLayer||'sidewalk_network',idKey:options.idKey||'coedit_id'});
type Point=[number,number];
const project=(raw:any):Point=>{
 requireValue(Array.isArray(raw)&&raw.length>=2&&raw.every(Number.isFinite)&&Math.abs(raw[0])<=180&&Math.abs(raw[1])<85.06,'Coediting needs finite longitude/latitude geometry.');
 return [6378137*raw[0]*Math.PI/180,6378137*Math.log(Math.tan(Math.PI/4+raw[1]*Math.PI/360))];
};
const segmentDistance=(point:Point,a:Point,b:Point)=>{
 const dx=b[0]-a[0],dy=b[1]-a[1],length=dx*dx+dy*dy;
 const t=length?Math.max(0,Math.min(1,((point[0]-a[0])*dx+(point[1]-a[1])*dy)/length)):0;
 return Math.hypot(point[0]-a[0]-t*dx,point[1]-a[1]-t*dy);
};
const orientation=(a:Point,b:Point,c:Point)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
function segmentsIntersect(a:Point,b:Point,c:Point,d:Point):boolean{
 const abC=orientation(a,b,c),abD=orientation(a,b,d),cdA=orientation(c,d,a),cdB=orientation(c,d,b);
 if(((abC>0&&abD<0)||(abC<0&&abD>0))&&((cdA>0&&cdB<0)||(cdA<0&&cdB>0)))return true;
 return segmentDistance(a,c,d)<=1e-7||segmentDistance(b,c,d)<=1e-7||segmentDistance(c,a,b)<=1e-7||segmentDistance(d,a,b)<=1e-7;
}
const segments=(points:Point[],closed=false):Array<[Point,Point]>=>{
 const pairs:Array<[Point,Point]>=[];for(let i=1;i<points.length;i++)pairs.push([points[i-1],points[i]]);
 if(closed&&points.length>2&&(points[0][0]!==points.at(-1)![0]||points[0][1]!==points.at(-1)![1]))pairs.push([points.at(-1)!,points[0]]);
 return pairs;
};
function inRing(p:Point,ring:Point[]):boolean{
 let inside=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];if(segmentDistance(p,a,b)<=1e-7)return true;
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }return inside;
}
const inPolygon=(p:Point,rings:Point[][])=>inRing(p,rings[0])&&!rings.slice(1).some(ring=>inRing(p,ring));
const polygonParts=(geometry:any):Point[][][]=>{
 const coordinates=geometry?.type==='Polygon'?[geometry.coordinates]:geometry?.type==='MultiPolygon'?geometry.coordinates:null;
 requireValue(Array.isArray(coordinates)&&coordinates.length,'Only Polygon and MultiPolygon coverage can be coordinated.');
 return coordinates.map((rings:any)=>{requireValue(Array.isArray(rings)&&rings.length,'A coverage polygon needs an outer ring.');return rings.map((ring:any)=>{requireValue(Array.isArray(ring)&&ring.length>=4,'A coverage ring needs at least four coordinates.');return ring.map(project);});});
};
const lineParts=(geometry:any):Point[][]=>{
 const coordinates=geometry?.type==='LineString'?[geometry.coordinates]:geometry?.type==='MultiLineString'?geometry.coordinates:null;
 requireValue(Array.isArray(coordinates)&&coordinates.length,'Only LineString and MultiLineString networks can be coordinated.');
 return coordinates.map((line:any)=>{requireValue(Array.isArray(line)&&line.length>=2,'A network line needs at least two coordinates.');return line.map(project);});
};
export interface CoeditingRelation {polygonId:string;networkId:string;method:'intersects'|'within-tolerance';distanceMetres:number;}
export interface CoeditingLayers {polygons:CoeditingCollection;network:CoeditingCollection;metadata?:Record<string,any>;typology?:CoeditingCollection;typologyMetadata?:Record<string,any>;}
const idOf=(feature:CoeditingFeature,key:string):string=>{
 const value=feature.properties?.[key];requireValue((typeof value==='string'&&value!=='')||(typeof value==='number'&&Number.isFinite(value)),`Each coordinated feature needs a stable ${key} value.`);return String(value);
};
export function featureIndex(fc:CoeditingCollection,key:string):Map<string,CoeditingFeature>{
 requireValue(fc?.type==='FeatureCollection'&&Array.isArray(fc.features),'Expected a feature collection.');requireValue(fc.features.length<=1000,'This coediting prototype accepts at most 1000 features per layer.');
 const result=new Map<string,CoeditingFeature>();for(const feature of fc.features){requireValue(feature?.type==='Feature','Invalid coordinated feature.');const id=idOf(feature,key);requireValue(!result.has(id),`Duplicate ${key} in one editable layer.`);result.set(id,feature);}return result;
}
export function buildCoeditingRelations(layers:CoeditingLayers,options:CoeditingOptions={}):CoeditingRelation[]{
 const {idKey}=coeditingNames(options),tolerance=options.toleranceMetres??0.5;
 requireValue(Number.isFinite(tolerance)&&tolerance>=0&&tolerance<=5,'Association tolerance must be between 0 and 5 metres.');
 const polygonIndex=featureIndex(layers.polygons,idKey),networkIndex=featureIndex(layers.network,idKey);
 const polygons=[...polygonIndex].filter(([,feature])=>feature.properties?.label==='Sidewalk').map(([id,feature])=>({id,parts:polygonParts(feature.geometry)}));
 const lines=[...networkIndex].map(([id,feature])=>({id,parts:lineParts(feature.geometry)}));
 const count=polygons.reduce((n,p)=>n+p.parts.reduce((a,rings)=>a+rings.reduce((b,ring)=>b+ring.length,0),0),0)+lines.reduce((n,line)=>n+line.parts.reduce((a,points)=>a+points.length,0),0);
 requireValue(count<=20000,'This coediting prototype accepts at most 20000 geometry vertices.');
 const bounds=(points:Point[])=>({left:Math.min(...points.map(p=>p[0])),bottom:Math.min(...points.map(p=>p[1])),right:Math.max(...points.map(p=>p[0])),top:Math.max(...points.map(p=>p[1]))});
 const preparedPolygons=polygons.map(polygon=>({...polygon,vertices:polygon.parts.flat(2).length,bounds:bounds(polygon.parts.flat(2))}));
 const preparedLines=lines.map(line=>({...line,vertices:line.parts.flat().length,bounds:bounds(line.parts.flat())}));
 const result:CoeditingRelation[]=[];let work=0;
 for(const polygon of preparedPolygons)for(const line of preparedLines){
  const dx=Math.max(0,polygon.bounds.left-line.bounds.right,line.bounds.left-polygon.bounds.right),dy=Math.max(0,polygon.bounds.bottom-line.bounds.top,line.bounds.bottom-polygon.bounds.top);
  if(Math.hypot(dx,dy)>tolerance)continue;
  work+=polygon.vertices*line.vertices*5;
  requireValue(work<=2000000,'The committed geometry is too complex for this bounded coordination prototype.');
  let distance=Infinity,intersects=false;
  for(const rings of polygon.parts){
   const boundaries=rings.flatMap(ring=>segments(ring,true));
   for(const part of line.parts){
    if(part.some(point=>inPolygon(point,rings))){intersects=true;distance=0;break;}
    for(const [a,b] of segments(part))for(const [c,d] of boundaries){
     if(segmentsIntersect(a,b,c,d)){intersects=true;distance=0;break;}
     distance=Math.min(distance,segmentDistance(a,c,d),segmentDistance(b,c,d),segmentDistance(c,a,b),segmentDistance(d,a,b));
    }
    if(intersects)break;
   }
   if(intersects)break;
  }
  if(intersects||distance<=tolerance)result.push({polygonId:polygon.id,networkId:line.id,method:intersects?'intersects':'within-tolerance',distanceMetres:distance});
 }
 return result;
}
/** Projected distances keep the existing Web Mercator tolerance convention. */
const DISTANCE_EPSILON = 1e-7;
type RelationBounds = {left:number;bottom:number;right:number;top:number};
type RelationPolygon = {id:string;parts:Point[][][];vertices:number;bounds:RelationBounds};
type RelationLine = {id:string;parts:Point[][];vertices:number;bounds:RelationBounds};

function relationGeometry(layers:CoeditingLayers,options:CoeditingOptions){
 const {idKey}=coeditingNames(options),tolerance=options.toleranceMetres??0.5;
 requireValue(Number.isFinite(tolerance)&&tolerance>=0&&tolerance<=5,'Association tolerance must be between 0 and 5 metres.');
 const polygons=[...featureIndex(layers.polygons,idKey)]
  .filter(([,feature])=>feature.properties?.label==='Sidewalk')
  .map(([id,feature])=>({id,parts:polygonParts(feature.geometry)}));
 const lines=[...featureIndex(layers.network,idKey)]
  .map(([id,feature])=>({id,parts:lineParts(feature.geometry)}));
 const bounds=(points:Point[]):RelationBounds=>({left:Math.min(...points.map(p=>p[0])),bottom:Math.min(...points.map(p=>p[1])),right:Math.max(...points.map(p=>p[0])),top:Math.max(...points.map(p=>p[1]))});
 const preparedPolygons:RelationPolygon[]=polygons.map(polygon=>{
  const vertices=polygon.parts.flat(2);
  for(const rings of polygon.parts)for(const ring of rings){
   requireValue(ring[0][0]===ring.at(-1)![0]&&ring[0][1]===ring.at(-1)![1],'Coordinated polygon rings must be closed.');
   requireValue(new Set(ring.slice(0,-1).map(point=>point.join(','))).size>=3,'A coordinated polygon ring needs three distinct vertices.');
  }
  return {...polygon,vertices:vertices.length,bounds:bounds(vertices)};
 });
 const preparedLines:RelationLine[]=lines.map(line=>{
  const vertices=line.parts.flat();
  requireValue(line.parts.every(part=>part.some(point=>point[0]!==part[0][0]||point[1]!==part[0][1])),'A coordinated network line needs nonzero length.');
  return {...line,vertices:vertices.length,bounds:bounds(vertices)};
 });
 const count=preparedPolygons.reduce((sum,p)=>sum+p.vertices,0)+preparedLines.reduce((sum,line)=>sum+line.vertices,0);
 requireValue(count<=20000,'This coediting prototype accepts at most 20000 geometry vertices.');
 return {polygons:preparedPolygons,lines:preparedLines,tolerance};
}

function boundsDistance(a:RelationBounds,b:RelationBounds):number{
 return Math.hypot(Math.max(0,a.left-b.right,b.left-a.right),Math.max(0,a.bottom-b.top,b.bottom-a.top));
}

/** Bounded preflight shared by the native join request and proximity step. */
export function validateCoeditingGeometry(layers:CoeditingLayers,options:CoeditingOptions={}):void{
 const {polygons,lines,tolerance}=relationGeometry(layers,options);
 let work=0;
 for(const polygon of polygons)for(const line of lines){
  if(boundsDistance(polygon.bounds,line.bounds)>tolerance+DISTANCE_EPSILON)continue;
  work+=polygon.vertices*line.vertices*5;
  requireValue(work<=2000000,'The committed geometry is too complex for this bounded coordination prototype.');
 }
}

/** Closest distance between two boundary segments, including degenerate ends. */
function boundarySegmentDistance(a:Point,b:Point,c:Point,d:Point):number{
 const u:[number,number]=[b[0]-a[0],b[1]-a[1]],v:[number,number]=[d[0]-c[0],d[1]-c[1]],w:[number,number]=[a[0]-c[0],a[1]-c[1]];
 const uu=u[0]*u[0]+u[1]*u[1],uv=u[0]*v[0]+u[1]*v[1],vv=v[0]*v[0]+v[1]*v[1];
 if(!uu)return segmentDistance(a,c,d);
 if(!vv)return segmentDistance(c,a,b);
 const uw=u[0]*w[0]+u[1]*w[1],vw=v[0]*w[0]+v[1]*w[1],denominator=uu*vv-uv*uv;
 const clamp=(value:number)=>Math.max(0,Math.min(1,value));
 let s=denominator>0?clamp((uv*vw-vv*uw)/denominator):0;
 let t=(uv*s+vw)/vv;
 if(t<0){t=0;s=clamp(-uw/uu);}
 else if(t>1){t=1;s=clamp((uv-uw)/uu);}
 return Math.hypot(w[0]+s*u[0]-t*v[0],w[1]+s*u[1]-t*v[1]);
}

/** Merge native exact matches with every additional positive-distance pair. */
export function buildCoeditingProximityRelations(
 layers:CoeditingLayers,
 options:CoeditingOptions={},
 exactRelations:CoeditingRelation[]=[],
):CoeditingRelation[]{
 validateCoeditingGeometry(layers,options);
 const {polygons,lines,tolerance}=relationGeometry(layers,options);
 const exact=new Map(exactRelations.map(relation=>[JSON.stringify([relation.polygonId,relation.networkId]),relation]));
 const result:CoeditingRelation[]=[];
 for(const polygon of polygons)for(const line of lines){
  const match=exact.get(JSON.stringify([polygon.id,line.id]));
  if(match){result.push(match);continue;}
  if(!tolerance||boundsDistance(polygon.bounds,line.bounds)>tolerance+DISTANCE_EPSILON)continue;
  let distance=Infinity;
  for(const rings of polygon.parts){
   const boundaries=rings.flatMap(ring=>segments(ring,true));
   for(const part of line.parts)for(const [a,b] of segments(part))for(const [c,d] of boundaries){
    distance=Math.min(distance,boundarySegmentDistance(a,b,c,d));
   }
  }
  // Exact intersections and touching are exclusively the native join's job.
  // A zero-distance result omitted by it never becomes a local exact fallback.
  if(distance>DISTANCE_EPSILON&&distance<=tolerance+DISTANCE_EPSILON){
   result.push({polygonId:polygon.id,networkId:line.id,method:'within-tolerance',distanceMetres:distance});
  }
 }
 return result;
}

export interface CoeditingPick {layer:'polygons'|'network';ids:string[];}
/** Numeric row indices are deliberately refused; native selectFields must name stable IDs. */
export function coeditingPick(interactions:unknown,options:CoeditingOptions={}):CoeditingPick|null{
 const names=coeditingNames(options);if(!Array.isArray(interactions)||!options.mapNodeId)return null;
 const events=interactions.filter((entry:any)=>entry?.nodeId===options.mapNodeId&&entry?.details?.autk_selection&&Number(entry.priority??entry.details.autk_selection.priority??0)===1);
 const event=events.at(-1),detail=event?.details?.autk_selection;if(!detail)return null;
 const layer=detail.layerRef===names.polygons?'polygons':detail.layerRef===names.network?'network':null;if(!layer)return null;
 if(detail.type==='UNDETERMINED'||(Array.isArray(detail.data)&&detail.data.length===0))return {layer,ids:[]};
 if(detail.type!=='POINT'||!Array.isArray(detail.data))return null;
 const ids=detail.data.map((row:any)=>row&&typeof row==='object'&&!Array.isArray(row)?row[names.idKey]:undefined);
 if(ids.some((id:any)=>!((typeof id==='string'&&id!=='')||(typeof id==='number'&&Number.isFinite(id)))))return null;
 return {layer,ids:[...new Set<string>(ids.map((id:any)=>String(id)))]};
}
export function coeditingOverlays(layers:CoeditingLayers,relations:CoeditingRelation[],pick:CoeditingPick|null,options:CoeditingOptions={}){
 const {idKey}=coeditingNames(options),polygons=featureIndex(layers.polygons,idKey),network=featureIndex(layers.network,idKey);
 const ids=new Set((pick?.ids||[]).filter(id=>(pick?.layer==='polygons'?polygons:network).has(id)));
 const related=relations.filter(link=>pick?.layer==='polygons'?ids.has(link.polygonId):ids.has(link.networkId));
 const polygonIds=new Set(related.map(link=>link.polygonId)),networkIds=new Set(related.map(link=>link.networkId));
 // Only the opposite geometry is overlaid. The native Map Editor owns the pick,
 // its handles and its in-progress drawing; no interaction echo is emitted.
 const polygonFeatures=pick?.layer==='network'?[...polygonIds].map(id=>polygons.get(id)!).filter(Boolean):[];
 const networkFeatures=pick?.layer==='polygons'?[...networkIds].map(id=>network.get(id)!).filter(Boolean):[];
 const collection=(features:CoeditingFeature[])=>({type:'FeatureCollection',features:features.map(feature=>({...feature,properties:{...feature.properties,coedit_related:1}}))});
 return {dataType:'outputs',data:[
  {dataType:'geodataframe',layerName:'related_polygons',layerType:'polygons',data:collection(polygonFeatures)},
  {dataType:'geodataframe',layerName:'related_network',layerType:'polylines',data:collection(networkFeatures)},
 ],metadata:{sidewalkCoeditingSelection:{selectedLayer:pick?.layer||null,selectedIds:[...ids],relatedPolygons:polygonFeatures.length,relatedNetworkLines:networkFeatures.length,associationCount:related.length,updates:'after-commit',readOnly:true}}};
}
