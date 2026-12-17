import type {StudioConfig} from './types';
import {geometryIssue} from './polygonEditing';
import {savedTrainingDataset} from './studioActions';

/** Match the server's explicit label and model prerequisites before starting a job. */
export function trainingReadiness(cfg:StudioConfig,history:any,active:any,fresh=false):string{
 if(!fresh&&!active)return 'Activate a model in Training history before training.';
 if(!cfg.dataset||!cfg.datasetVersion)return 'Select a tile and open Gallery polygons in Studio first.';
 const selected=savedTrainingDataset(cfg)!.tiles.filter(t=>t.review.selected);
 const invalid=selected.find(t=>geometryIssue(t));
 if(invalid)return `Tile ${invalid.tileId}: ${geometryIssue(invalid)}`;
 if(selected.length<2||new Set(selected.map(t=>t.groupId)).size<2)return 'Label and Save polygons on tiles from at least two spatial groups.';
 if(selected.length>16)return 'Select at most 16 reviewed tiles for one training run.';
 if(selected.some(t=>t.review.decision==='pending'||!t.review.annotations.some(a=>a.classId!==255)&&t.review.labelRule!=='complete-tile'))return 'Each selected tile needs saved Sidewalk or Not sidewalk polygons.';
 if(!fresh&&active&&!active.canFineTune)return active.fineTuneReason||'The active model supports prediction only. Load a model with a compatible training checkpoint to fine-tune it.';
 if(fresh&&!history.initialization?.available)return `New training unavailable: ${history.initialization?.reason||'Checking the required pretrained encoder…'}`;
 return '';
}
