import React from 'react';
import {api} from './api';
import {CatalogModelChooser} from './CatalogModelChooser';
import {ui,Button,ModelDetailsLink,modelActionButtonStyle} from './ui';
import {ModelDetailsBox,TrainingHistory} from './TrainingHistory';
import {trainingReadiness} from './trainingReadiness';
import type {StudioConfig} from './types';

export function useModelManagement(cfg:StudioConfig,ref:React.MutableRefObject<StudioConfig>,persist:(c:StudioConfig,reason?:'select-catalog')=>void|Promise<void>,status:(text:string,error?:boolean)=>void,browseCatalogModels?:()=>Promise<void>,enabled=true,context?:{predictionTarget?:string;beforeTrain?:()=>Promise<void>;selectCatalogModel?:(id:string)=>Promise<void>}){
 const available=React.useRef(enabled);available.current=enabled;
 const predictionTarget=context?.predictionTarget||'Tile Edit';
 const [workspace,setWorkspace]=React.useState(()=>enabled?(cfg.modelWorkspaceId||`studio-${crypto.randomUUID()}`):'');
 const workspaceRef=React.useRef(workspace);workspaceRef.current=workspace;
 React.useEffect(()=>{if(enabled&&((cfg.modelWorkspaceId&&cfg.modelWorkspaceId!==workspace)||!workspace))setWorkspace(cfg.modelWorkspaceId||`studio-${crypto.randomUUID()}`);},[enabled,workspace,cfg.modelWorkspaceId]);
 const [history,setHistory]=React.useState<any>({entries:[],activeId:null});
 const [busy,setBusy]=React.useState(false);const lock=React.useRef(false);
 const [modelDragOver,setModelDragOver]=React.useState(false);
 const [modelDetailsOpen,setModelDetailsOpen]=React.useState(false);const modelDetailsId=React.useId();
 const [feedback,setFeedback]=React.useState({text:'',error:false});
 const report=(text:string,error=false)=>{if(!available.current)return;if(alive.current)setFeedback({text,error});status(text,error);};
 const alive=React.useRef(true);React.useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 const requireWorkspace=()=>{if(!available.current||!workspace||(ref.current.modelWorkspaceId&&ref.current.modelWorkspaceId!==workspace))throw Error('Correct the saved Model Studio configuration and reload the workflow before using model actions.');};
 const reload=async()=>{requireWorkspace();const h=await api(`/studios/${workspace}/history`);if(!Array.isArray(h?.entries))throw Error('Model history is unavailable');if(alive.current&&available.current&&workspaceRef.current===workspace)setHistory(h);return h;};
 React.useEffect(()=>{if(!enabled||!workspace||(cfg.modelWorkspaceId&&cfg.modelWorkspaceId!==workspace))return;setHistory({entries:[],activeId:null});void Promise.resolve(persist({...ref.current,modelWorkspaceId:workspace})).catch(e=>report(String(e),true));void (async()=>{
  if(ref.current.trainedModelId)try{await api(`/studios/${workspace}/history`,{action:'attach',runId:ref.current.trainedModelId});}catch(e){report(`Previous checkpoint reference unavailable: ${String(e)}`,true);}
  await reload();
 })().catch(e=>report(String(e),true));},[workspace,enabled,cfg.modelWorkspaceId]);
 const selectedModel=history.entries.find((e:any)=>e.id===history.activeId);
 const contextKey=JSON.stringify([selectedModel?.id,selectedModel?.version,cfg.dataset?.tiles.map(t=>[t.grid.height,t.grid.width])]);
 const [contextCheck,setContextCheck]=React.useState<{key:string;error?:string}|null>(null);
 const active=!enabled?undefined:selectedModel?.packageId&&cfg.dataset&&(contextCheck?.key!==contextKey||contextCheck.error)?{...selectedModel,canInfer:false,canFineTune:false,fineTuneReason:contextCheck?.key===contextKey?contextCheck.error:'Checking model compatibility with tile resources…'}:selectedModel;
 React.useEffect(()=>{
  if(!enabled||!selectedModel?.packageId||!ref.current.dataset)return;
  let canceled=false;
  api('/models/validate',{packageId:selectedModel.packageId,version:selectedModel.version,grids:ref.current.dataset.tiles.map(t=>t.grid)}).then(()=>{if(!canceled)setContextCheck({key:contextKey});}).catch(e=>{if(!canceled){setContextCheck({key:contextKey,error:String(e)});report(String(e),true);}});
  return()=>{canceled=true;};
 },[contextKey,enabled]);
 const action=async(body:any)=>{requireWorkspace();const h=await api(`/studios/${workspace}/history`,body);if(!available.current||workspaceRef.current!==workspace)return;setHistory(h);await persist({...ref.current,modelWorkspaceId:workspace});if(body.action==='activate')report(`Active model selected. Use Apply model in ${predictionTarget} to run a prediction.`);if(body.action==='deactivate')report('Model deactivated. Activate a model before training or prediction.');if(body.action==='rename')report('Model name saved in this Studio.');};
 const train=async(fresh=false)=>{
  requireWorkspace();if(lock.current)return;const c=ref.current;if(!c.datasetVersion)throw Error('Save annotations before training');
  const issue=trainingReadiness(c,history,active,fresh);if(issue)throw Error(issue);
  lock.current=true;setBusy(true);report('Starting training…');
  try{
   await context?.beforeTrain?.();requireWorkspace();
   if(ref.current.datasetVersion!==c.datasetVersion)throw Error('The saved training labels changed. Review them before starting training.');
   const run=await api(`/studios/${workspace}/train`,{datasetVersion:c.datasetVersion,mode:fresh?'fresh':'fine-tune'});
   if(!available.current)return;
   await reload();report(`Training is running · ${run.runId.slice(0,12)}. The active model stays unchanged.`);
   let record=run;while(record.status==='running'){await new Promise(r=>setTimeout(r,600));if(!alive.current||!available.current)return;record=await api(`/jobs/${run.runId}`);}
   await reload();if(record.status!=='done')throw Error(record.error||'Training failed');
   report('Training completed. Open Training history below, review the result and click Activate model to activate it.');
  }finally{lock.current=false;if(alive.current)setBusy(false);}
 };
 React.useEffect(()=>{if(!enabled||!workspace||!history.entries.some((e:any)=>e.status==='running')||busy)return;const timer=setTimeout(()=>void reload().catch(e=>report(String(e),true)),1000);return()=>clearTimeout(timer);},[history,busy,enabled,workspace]);
 const wrap=(fn:()=>Promise<any>)=>void fn().catch(e=>report(String(e),true));
 const grids=()=>ref.current.dataset?.tiles.map(t=>t.grid);
 const validate=async(packageId:string)=>{
  requireWorkspace();
  report('Checking the selected model’s compatibility…');
  try{return await api('/models/validate',{packageId,grids:grids()});}
  catch(e){report(String(e),true);throw e;}
 };
 const select=async(packageId:string,validated:any)=>{
  requireWorkspace();
  try{
   const h=await api(`/studios/${workspace}/history`,{action:'select-catalog',packageId,version:validated.version,grids:grids()});
   if(!alive.current||!available.current)return [];
   setHistory(h);
   const refs=h.entries.filter((e:any)=>e.packageId).map((e:any)=>({id:e.packageId,name:e.name}));
   await persist({...ref.current,modelWorkspaceId:workspace,modelReferences:refs},'select-catalog');
   report('Loaded from Model Catalog. Active model selected; no model job started.');
   return refs;
  }catch(e){report(String(e),true);throw e;}
 };
 const modelDropBinding={hint:'Drop a compatible Sidewalk model here.',validate,select,onDragState:setModelDragOver};
 const browse=async()=>{
  requireWorkspace();
  if(!browseCatalogModels)throw Error('Model Catalog is unavailable in this view.');
  await browseCatalogModels();
 };
 const freshIssue=trainingReadiness(cfg,history,null,true);
 const settingsContent=<>
  <div role="group" aria-label="Active model" style={{display:'flex',flexDirection:'column',gap:5,minWidth:0}}>
   <p style={ui.helper}>Active model</p>
   <div data-sidewalk-model-drop="true" data-drag-active={modelDragOver?'true':'false'} aria-busy={busy} style={{display:'flex',alignItems:'center',gap:8,minWidth:0,minHeight:38,padding:'4px 6px',border:`1px dashed ${modelDragOver?'var(--curio-accent-sky-fg)':'var(--curio-border-strong)'}`,borderRadius:6,background:modelDragOver?'var(--curio-accent-sky-bg)':'var(--curio-card-bg)'}}>
    <span title={active?.name} style={{flex:1,minWidth:0,overflow:'hidden',textOverflow:'ellipsis',whiteSpace:'nowrap',fontWeight:active&&!modelDragOver?600:400,color:modelDragOver?'var(--curio-accent-sky-fg)':active?'var(--curio-text-primary)':'var(--curio-text-secondary)'}}>{modelDragOver?'Drop to use this model':active?.name||'Drop a model from Model Catalog here'}</span>
    {active&&!modelDragOver&&<span style={{flex:'none',padding:'2px 6px',borderRadius:4,fontSize:'var(--curio-font-size-xs)',fontWeight:600,background:'var(--curio-kind-model-bg)',color:'var(--curio-kind-model-on-tint)'}}>MODEL</span>}
    <Button disabled={busy} style={{...modelActionButtonStyle,border:'1px solid var(--curio-accent-sky-fg)',background:'var(--curio-card-bg)',color:'var(--curio-accent-sky-fg)'}} onClick={()=>wrap(browse)}>Model Catalog</Button>
   </div>
   <p style={ui.helper}>Drop a compatible model from Model Catalog to replace the active model.</p>
   <CatalogModelChooser selectCatalogModel={context?.selectCatalogModel} disabled={busy}/>
  </div>
  <div role="group" aria-label="Model actions" style={{...ui.row,marginTop:8}}>
   <ModelDetailsLink aria-expanded={modelDetailsOpen} aria-controls={modelDetailsId} onClick={()=>setModelDetailsOpen(!modelDetailsOpen)}/>
  </div>
  <div id={modelDetailsId} hidden={!modelDetailsOpen} style={{marginTop:6}}>
   <p style={ui.helper}>Version: {active?.version||'None'}</p>
   <p style={ui.helper}>{active?.details?.head==='full'?'Can add missing sidewalks and remove incorrect predictions. Review the draft before saving.':active?.packageId==='model.sidewalk.stewards-recife@1'?'Adds missing sidewalks while preserving existing predictions.':active?`Uses this version for ${predictionTarget} predictions.`:'Choose a model from the catalog or a completed training run.'}</p>
   {active&&<p style={ui.helper}>{active.canFineTune?'Prediction and fine-tuning supported.':active.fineTuneReason||'Prediction only; no compatible training checkpoint.'}</p>}
   {active&&<ModelDetailsBox value={active.details} label={`${active.name} model details`}/>}
  </div>
  <details data-testid="studio-advanced-training" style={{marginTop:8}}>
   <summary style={{...ui.helper,fontWeight:600,cursor:'pointer',padding:'6px 0'}}>Advanced options</summary>
   <p style={{...ui.helper,margin:'4px 0 8px'}}>Starts a separate model using a pretrained encoder and your saved annotations.</p>
   <Button style={modelActionButtonStyle} disabled={busy||!!freshIssue} title={freshIssue||'Train a separate new model from the saved examples'} onClick={()=>wrap(()=>train(true))}>Train new model</Button>
   {!history.initialization?.available&&<p role="note" style={{...ui.helper,marginTop:6}}>New training unavailable: {history.initialization?.reason||'Checking the required pretrained encoder…'}</p>}
  </details>
 </>;
 const historyContent=<TrainingHistory history={history} busy={busy} action={action} register={async(entry:any)=>{requireWorkspace();await api('/models/register',{runId:entry.runId,name:entry.name});window.dispatchEvent(new CustomEvent('curio:package-catalog-refresh'));report('Saved version to Model Catalog. Active model unchanged.');}} report={report}/>;
 return {workspace,history,active,busy,train,settingsContent,historyContent,modelDropBinding:enabled?modelDropBinding:undefined,modelDragOver,feedback};
}
