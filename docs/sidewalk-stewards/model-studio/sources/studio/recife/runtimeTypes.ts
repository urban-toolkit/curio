import type React from 'react';

/** Structural subset of Curio's package behavior API; no runtime import. */
export interface SidewalkBehaviorData {
  selectCatalogModel?: (id:string)=>Promise<void>;
  browseCatalogModels?: ()=>Promise<void>;
  pythonInterpreter?: { interpretCode: (...args: any[]) => void };
  nodeType?: string;
  inputTypes?: string[];
  agentsDataflowId?: string;
  workflowName?: string;
  nodeExecProv?: (...args: any[]) => void;
  nodeId: string;
  defaultCode?: string;
  input: unknown;
  inputSlots?: unknown[];
  interactions?: unknown;
  outputCallback: (nodeId: string, output: unknown) => void;
  interactionsCallback: (interactions: unknown, nodeId: string) => void;
}

export interface SidewalkNodeState {
  code: string;
  setCode: (code: string) => void;
  setOutput: (status: { code: string; content: string }) => void;
}

export interface SidewalkBehaviorResult { contentComponent?: React.ReactNode; modelDropBinding?: unknown; disablePlay?: boolean; sendCodeOverride?: (code: string) => Promise<void>; }
