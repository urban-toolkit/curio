import { useState, useEffect, useRef } from 'react';
import { NodeTemplateId } from '../registry/types';
import { ICodeDataContent, MissingModuleNotice } from '../types';
import { Starter, useStarterContext } from '../providers/StarterProvider';
import { useUserContext } from '../providers/UserProvider';
import { useFlowContext } from '../providers/FlowProvider';
import { reportFromNodeOutput, reportNodeRuntime } from '../services/nodeRuntimeReport';
import { OUT_OF_DATE, runKeyOf } from '../utils/references/runKeys';
import { noteCodeEdit } from '../utils/references/codeEdits';
import { nobodyHasWritten } from '../utils/starterSpec';

export interface NodeOutput {
  code: string;
  content: ICodeDataContent | string;
  outputType?: string;
  /** Set only on a failed run that ended in a ModuleNotFoundError (#299). */
  missingModule?: MissingModuleNotice | null;
  /**
   * On a run's success: the run key (`runKeyOf`) the run started with,
   * which the node is stamped with. A value changed while it ran then leaves
   * the node stale.
   */
  runKey?: string;
  /**
   * On `exec`: the node draws nothing yet. It waits for what the server
   * prepares, a map's tiles, which can take minutes. An input that lands
   * meanwhile is drawn at once, in that draw's place (UniversalNode).
   */
  waits?: boolean;
  /**
   * On `exec`: a map draws, as its dataflow opens, the result it was left
   * with, in this file. It is no run of the node (autkGrammarBehavior).
   */
  opensWith?: string;
  /**
   * On `exec`: a chart or a map draws, by itself, an input that brings nothing
   * new here (utils/restoredInput). It is no run of the node.
   */
  onlyShown?: boolean;
  /**
   * On a map's outcome, on a dashboard: the outputs it read that name a
   * raster the dataflow no longer has, which the page asks to be made again
   * (useDashboardRun).
   */
  gone?: string[];
}

export function useNodeState(data: any, nodeType: NodeTemplateId) {
  const [output, setOutput] = useState<NodeOutput>(data.output ?? { code: '', content: '', outputType: '' });
  const [code, setCode] = useState<string>(data.code ?? '');
  const [sendCode, setSendCode] = useState<any>();
  const [templateData, setTemplateData] = useState<Starter | any>({});
  const [newTemplateFlag, setNewTemplateFlag] = useState(false);
  const [showTemplateModal, setShowTemplateModal] = useState(false);
  const [showDescriptionModal, setShowDescriptionModal] = useState(false);

  const { editUserStarter } = useStarterContext();
  const { user } = useUserContext();
  const { projectId } = useFlowContext();

  // The data the code was last written on: the code it held before, and the
  // code it holds for the editor to take (`defaultCode`).
  const writtenRef = useRef<{ data: any; before: unknown; defaultCode: unknown } | null>(null);

  useEffect(() => {
    writtenRef.current = { data, before: data.code, defaultCode: data.defaultCode };
    data.code = code;
    // The flow's state does not see this write, so a view that reads every
    // node's code (codeEdits) is told here.
    noteCodeEdit();
  }, [code]);

  // The canvas can hand the node a copy of its data made just before that
  // write: a run's result that lands in the render a keystroke does spreads
  // the data as it was, while React Flow, which takes the canvas's nodes in
  // an effect, still draws the node with the data written on. The copy holds
  // the code from before the write and the same code for the editor, so the
  // editor's code is written on it too. Data that brings the editor other
  // code keeps it, and the editor's change writes it here once taken.
  useEffect(() => {
    const written = writtenRef.current;
    if (!written || written.data === data) return;
    writtenRef.current = { data, before: data.code, defaultCode: data.defaultCode };
    if (data.code === code || data.code !== written.before || data.defaultCode !== written.defaultCode) return;
    data.code = code;
    noteCodeEdit();
  }, [data]);

  // The content the last run ran. New rows draw a chart again with no run, and
  // what was typed since is not what it drew. The starter Curio drew is not
  // the node's content, which stays empty.
  const ranRef = useRef<{ code?: string; running: boolean }>({ running: false });

  // Mirrored by direct mutation rather than setNodes, deliberately: a setNodes
  // per keystroke re-rendered the whole canvas (dev/70). reactFlow.getNodes()
  // still sees these, which is what lets playNodesUpTo read them.
  //
  // `executedCode` records the source that produced the current successful
  // output, so playNodesUpTo can tell a cached result apart from a stale one.
  // A comparison rather than a dirty flag on purpose: Curio's Monaco editors are
  // uncontrolled and useMonacoExternalValue applies external content with
  // executeEdits, so a project load or an agent write re-enters the change
  // handler in a real browser - a flag set there would mark every node dirty
  // straight after a load, while identical content compares equal.
  useEffect(() => {
    data.output = output;
    // #662: the key includes the node's widget values and the ids its
    // selection tags hold, so a new value or a new selection re-runs it. A
    // run's result carries the key it started with: one taken now would hide
    // a value changed while it ran.
    if (output?.code === 'success') {
      data.executedCode = output.runKey ?? runKeyOf(code, data.widgets, data.selections);
    }
    // dev/135: the node instance already held its own outcome here — and only
    // here, in memory, so an agent asked about a node that had just failed in
    // the BROWSER was told `never-executed` (the owner's `a29d1ad8`). This is
    // the ONE chokepoint every kind crosses, sandbox and browser alike, so
    // reporting from it covers Vega, Autark, the pool, the simple
    // view, the spatial join, the export and the render boundary at once — and
    // a kind added later is covered by construction. Fire and forget: nothing
    // is awaited, a repeat is deduplicated, and a failed report is silent. A
    // restored result that is out of date says nothing of the node as it is.
    const ran = ranRef.current;
    if (output?.code === 'exec') ran.running = true;
    else if (ran.running || ran.code === undefined) {
      ranRef.current = { code: nobodyHasWritten({ ...data, code }) ? '' : code, running: false };
    }
    const report = output?.runKey === OUT_OF_DATE ? null : reportFromNodeOutput(output, {
      dataflowId: projectId ?? '',
      nodeId: data?.nodeId ?? '',
      code: ranRef.current.code,
    });
    if (report) void reportNodeRuntime(report);
  }, [output]);

  useEffect(() => {
    if (data.templateId != undefined) {
      setTemplateData({
        id: data.templateId,
        type: nodeType,
        name: data.templateName,
        description: data.description,
        accessLevel: data.accessLevel,
        code: data.defaultCode,
        custom: data.customTemplate,
      });
    }
  }, [data.templateId]);

  const setTemplateConfig = (template: Starter) => setTemplateData({ ...template });

  const promptModal = (newTemplate: boolean = false) => {
    setNewTemplateFlag(newTemplate);
    setShowTemplateModal(true);
  };

  const closeModal = () => setShowTemplateModal(false);
  const promptDescription = () => setShowDescriptionModal(true);
  const closeDescription = () => setShowDescriptionModal(false);

  const updateTemplate = (template: Starter) => {
    setTemplateConfig(template);
    editUserStarter(template);
  };

  const setSendCodeCallback = (_sendCode: any) => setSendCode(() => _sendCode);

  return {
    output, setOutput,
    code, setCode,
    sendCode,
    templateData, setTemplateData,
    newTemplateFlag,
    showTemplateModal,
    showDescriptionModal,
    user,
    setTemplateConfig,
    promptModal,
    closeModal,
    promptDescription,
    closeDescription,
    updateTemplate,
    setSendCodeCallback,
    // dev/90 A15: per-instance appearance for presentation behaviors —
    // mirrors the canonical data.appearance (generated bundles read it here).
    appearance: data?.appearance,
  };
}
