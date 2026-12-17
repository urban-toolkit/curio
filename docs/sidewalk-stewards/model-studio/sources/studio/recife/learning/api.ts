export const backend=()=> (window as any).curio?.backendUrl || '';
export const authHeaders=()=>({'Content-Type':'application/json',Authorization:`Bearer ${decodeURIComponent(document.cookie.match(/(?:^|;\s*)session_token=([^;]*)/)?.[1]||'')}`});
export async function api(path:string,body?:any,signal?:AbortSignal):Promise<any>{
 const r=await fetch(`${backend()}/api/sidewalk-learning${path}`,{method:body===undefined?'GET':'POST',headers:authHeaders(),body:body===undefined?undefined:JSON.stringify(body),signal});
 const result=await r.json();if(!r.ok)throw Error(result.error||`HTTP ${r.status}`);return result;
}
export function unpack(input:any):any {
 if(typeof input==='string'){try{return unpack(JSON.parse(input));}catch{return {};}}
 if(input?.dataType==='dict')return unpack(input.data);
 if(input?.dataType==='outputs')return Object.assign({},...(input.data||[]).map(unpack));
 return input||{};
}

/** Resolve the same artifact envelopes used by Curio Data Loading, without guessing resources. */
export async function readPreparedDataset(input:any):Promise<any|null>{
 const {fetchData}=await import('../resourceResolver');
 let value=input;
 for(let depth=0;depth<8;depth++){
  if(value==null||value==='')return null;
  if(typeof value==='string'){try{value=JSON.parse(value);}catch{value=await fetchData(value);}continue;}
  if(value?.schema==='sidewalk-learning.dataset/v1')return value;
  if(value?.datasetVersion)return api(`/datasets/${value.datasetVersion}`);
  if(value?.dataType==='outputs'){
   const found=(await Promise.all((value.data||[]).map(readPreparedDataset))).filter(Boolean);if(found.length!==1)throw Error('Connect exactly one explicit learning dataset');return found[0];
  }
  if(value?.dataType==='dict'){value=value.data;continue;}
  if(value?.path){value=await fetchData(value.path);continue;}
  if(typeof value==='object'&&!Object.keys(value).length)return null;
  throw Error('Expected an explicit Sidewalk learning dataset or saved version reference');
 }
 throw Error('Too many nested input resource references');
}
