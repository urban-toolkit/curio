import { AccessLevelType } from "../constants";
import { IInteraction, IPropagation } from "../providers/FlowProvider";
import { PythonInterpreter } from "../PythonInterpreter";
import { JavaScriptInterpreter } from "../JavaScriptInterpreter";
import type { OutputOptions } from "../providers/flow/flowTypes";

/**
 * Represents the content structure of code data
 */
export interface ICodeDataContent {
  dataType: string;
  data: any;
  metadata?: any;
  path?: string;
}

/**
 * Represents code with its associated content
 */
/**
 * A library a failed node run turned out to be missing (#299), as reported by
 * ``/processPythonCode``. Null on every run that did not end in a
 * ``ModuleNotFoundError``.
 *
 * ``installable`` is the whole decision: it means the name is a legal
 * distribution name, is not stdlib, is not Curio's own, is not a module a
 * package ships, and nothing installed already provides it. It does NOT mean
 * the distribution exists on PyPI - the backend deliberately does not ask, so
 * the install is an attempt and pip's own failure is what the user sees when
 * the guess is wrong.
 */
export interface MissingModuleNotice {
  module: string;
  distribution: string | null;
  installable: boolean;
  reason:
    | "stdlib"
    | "curio-provided"
    | "unsafe-name"
    | "installed-but-broken"
    | "installed-not-visible"
    // The instance does not allow installs, or this caller may not ask for one.
    | "install-disabled"
    // A module of a catalog package the account has not added: `package`.
    | "package-not-added"
    // A module the catalog's copy of a package the account has ships, and
    // the account's copy does not: `package`, with the catalog's `version`,
    // which is newer ("package-update") or not ("package-version").
    | "package-update"
    | "package-version"
    // A module of a package the account has, which only `nodes` import.
    | "package-module"
    // Nothing failed: the node is of a package only the dataflow's owner has,
    // and did not run for someone who has only the dataflow's link. `package`
    // is that package, `why` no stored result shows, and `from` how to get it.
    | "package-needed"
    | null;
  detail: string | null;
  /** The package that ships the module, for the package reasons. */
  package?: MissingModulePackage | null;
  /** "package-module": the labels of the nodes that import the module. */
  nodes?: string[];
  /** "package-needed": something the stored result was made from changed, or
   *  nothing is stored. */
  why?: "changed" | "no-result";
  /** "package-needed": a guest of a hosted Curio signs in to add a package,
   *  the shared catalog has this one, or only the dataflow's owner does. */
  from?: "guest" | "catalog" | "owner";
}

/** A package as a missing-module notice names it. */
export interface MissingModulePackage {
  /** The package's id, without its major. */
  id: string;
  /** "model" for a package of the Model Catalog, "node" for the Node Catalog's. */
  kind: "node" | "model";
  /** The name its catalog lists it by. */
  name: string;
  /** "package-update" and "package-version": the catalog's version that ships the module. */
  version?: string | null;
}

export interface ICodeData {
  code: string;
  content: ICodeDataContent | string;
  outputType?: string;
  missingModule?: MissingModuleNotice | null;
}

/**
 * Represents the data structure for a workflow node
 */
export interface INodeData {
  nodeId: string;
  input?: any;
  defaultCode?: string;
  pythonInterpreter?: PythonInterpreter;
  jsInterpreter?: JavaScriptInterpreter;
  /**
   * `options.selectionEcho`: the output is a selection coming back, not new
   * data (see utils/selectionEcho); `options.endsNoRun`: it ends no run;
   * `options.ranNothing`: nor did the node run anything for it;
   * `options.onlyShown`: it holds nothing new here
   * (providers/flow/flowTypes `OutputOptions`).
   */
  outputCallback?: (nodeId: string, output: string, options?: OutputOptions) => void;
  codeChangeCallback?: (nodeId: string, output: string) => void;
  interactionsCallback?: (interactions: any, nodeId: string) => void;
  propagationCallback?: (propagation: IPropagation) => void;
  propagation?: any;
  description?: string;
  source?: string;
  /** A node with several input ports (the Spatial Join): what each port holds, by handle (FlowProvider). */
  portInputs?: Record<string, unknown>;
  templateId?: string;
  templateName?: string;
  accessLevel?: AccessLevelType;
  hidden?: boolean;
  nodeType: string;
  customTemplate?: boolean;
  interactions?: IInteraction[];
  triggerExec?: number;
  /** Bumped when a run does not run this node because a node feeding it failed. */
  skipExec?: number;
  /** What the node shows for that run in place of an outcome. */
  skipReason?: string;
  /** Whether that was for a package a node above needs, so nothing failed. */
  skipNeedsPackage?: boolean;
}

