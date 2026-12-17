import type { SidewalkBehaviorData, SidewalkNodeState } from '../runtimeTypes';
export type Data=SidewalkBehaviorData;
export type State=SidewalkNodeState;
export type Point=[number,number];
export interface Geometry {type:'Polygon'|'MultiPolygon';coordinates:any;}
export interface Annotation {annotationId:string;classId:0|1|255;geometry:Geometry;}
export interface Tile {sourceWarnings?:string[];maskPolygonIoU?:number;sourceFiles?:Record<string,{path:string;sha256?:string}>;tileId:string;groupId:string;sourceHash:string;grid:{crs:string;bounds:[number,number,number,number];zoom:number;width:number;height:number;mapping:string};resources:any;original:Geometry[];suggestions:Candidate[];review:{decision:string;selected:boolean;labelRule:string;annotations:Annotation[];annotationVersion:string};openedCandidateId?:string;}
export interface Candidate {suggestionId:string;geometry?:Geometry|null;geometries?:Geometry[];operation?:string;method:string;description?:string;modelId?:string;}
export interface Dataset {schema:string;datasetId:string;classes:any;tiles:Tile[];[key:string]:any;}
export type Operation='generate'|'train'|'fine-tune'|'predict';
export interface Draft {past:Annotation[][];future:Annotation[][];savedAnnotations?:string;savedReview?:string;}
export interface StudioConfig {schema?:string;dataset?:Dataset;datasetVersion?:string;sourceVersion?:string;activeTileId?:string;operation?:Operation;settings?:any;drafts?:Record<string,Draft>;galleryVersion?:string;galleryPayload?:any;trainedModelId?:string;trainedModel?:any;modelPackageId?:string;prediction?:any;predictionRunId?:string;selectedCandidateIds?:string[];revision?:number;[key:string]:any;}
