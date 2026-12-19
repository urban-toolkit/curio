import type {CoeditingFeature, CoeditingOptions} from './coeditingGeometry';

export interface NativePredictionReference {
  runId: string;
  tileId: string;
  datasetVersion: string;
  sourceHash: string;
  modelVersion: string;
  editorCodeHash: string;
  polygonSignature: string;
  requestHash?: string;
}

export interface NativePredictionCandidate {
  id: string;
  kind: 'polygon' | 'line';
  feature: CoeditingFeature;
}

export interface NativeLearningSettings {
  datasetVersion: string;
  sourceVersion: string;
  modelWorkspaceId?: string;
  modelReferences?: Array<{id: string; name: string}>;
  prediction?: NativePredictionReference;
  savedPolygonSignature?: string;
  savedPolygonSignatures?: Record<string, string>;
  regionalPrediction?: NativePredictionReference;
  regionalPredictions?: Record<string, NativePredictionReference>;
}

export function regionalPredictionForTile(settings: NativeLearningSettings | undefined, tileId: string) {
  return settings?.regionalPredictions?.[tileId]
    ?? (settings?.regionalPrediction?.tileId === tileId ? settings.regionalPrediction : undefined);
}

export interface NativeLearningOptions extends CoeditingOptions {
  /** A declared pilot tile scopes a committed region without a regional tile service. */
  pilotTileId?: string;
  downstreamEditorId?: string;
  readSettings?: (code: string) => Record<string, any>;
  writeSettings?: (code: string, settings: Record<string, unknown>) => string;
  networkSuggestions?: {tileId: string; editorNodeId?: string};
  learning?: NativeLearningSettings;
  predictionReview?: NativePredictionReviewOptions;
  regionalLearning?: {sourceId: string; polygonLayer: string; networkLayer: string};
}

export interface NativePredictionReviewOptions {
  nodeId: string;
  adapterNodeId: string;
}
