/**
 * The flow context, apart from the provider that fills it (`FlowProvider.tsx`,
 * which exports it all again): the provider brings the whole canvas, and a page
 * that draws no dataflow, such as the Data Catalog, or a dataset's details over
 * it, only asks whether there is one. Outside a provider each value is empty.
 */
import { createContext, useContext } from "react";
import type { FlowContextProps, NodeActionsContextProps } from "./flowContextTypes";

export const NodeActionsContext = createContext<NodeActionsContextProps>({
    workflowNameRef: { current: "" },
    workflowName: "DefaultWorkflow",
    applyRemoveChanges: () => {},
    setPinForDashboard: () => {},
    allMinimized: 0,
    setAllMinimized: () => {},
    expandStatus: 'expanded',
    setExpandStatus: () => {},
    updateDataNode: () => {},
    updateDefaultCode: () => {},
    workflowGoal: "",
    acceptSuggestion: () => {},
    setWorkflowName: () => {},
});

export const useNodeActionsContext = () => useContext(NodeActionsContext);

export const FlowContext = createContext<FlowContextProps>({
    nodes: [],
    edges: [],
    outputs: [],
    setOutputs: () => { },
    setInteractions: () => { },
    interactionsCallback: () => { },
    applyNewPropagation: () => { },
    addNode: () => { },
    onNodesChange: () => { },
    onEdgesChange: () => { },
    onConnect: () => { },
    handOverAlongEdges: () => { },
    isValidConnection: () => true,
    onEdgesDelete: () => { },
    onNodesDelete: () => { },
    setPinForDashboard: () => { },
    dashboardOn: false,
    dashboardLocked: true,
    isDashboardSource: () => false,
    setDashboardLocked: () => { },
    applyNewOutput: () => { },
    hydrateRestoredOutputs: () => { },

    // NEW CODE
    dashboardPins: {},
    workflowNameRef: { current: "" },
    workflowDescriptionRef: { current: "" },
    workflowDescription: "",
    setWorkflowDescription: () => {},
    loading: false,
    suggestionsLeft: 0,
    workflowGoal: "",
    workflowGoalRef: { current: "" },
    allMinimized: 0,
    expandStatus: 'expanded',
    setWorkflowGoal: () => {},

    applyRemoveChanges: () => { },
    applyReviewedRemovals: () => { },
    setWorkflowName: () => { },
    setAllMinimized: () => { },
    setExpandStatus: () => { },
    eraseWorkflowSuggestions: () => {},
    updateDataNode: () => {},
    flagBasedOnKeyword: () => {},
    updateSubtasks: () => {},
    updateKeywords: () => {},
    updateDefaultCode: () => {},
    applyNodeContent: () => {},
    applyNodeSettings: () => {},
    updateWarnings: () => {},
    cleanCanvas: () => {},
    acceptSuggestion: () => {},
    loadParsedTrill: async () => { },
    packages: [],
    setPackages: () => {},
    addPackage: () => {},
    removePackage: () => {},
    dataflowDatasets: [],
    setDataflowDatasets: () => {},
    pendingInstalls: [],
    beginPendingInstall: () => {},
    endPendingInstall: () => {},
    failPendingInstall: () => {},

    // Project defaults
    projectId: null,
    projectName: "",
    projectDirty: false,
    projectSavedAt: null,
    boundDoc: null,
    whenChangesKept: async () => true,
    nodeExecStatus: {},
    viewerMode: "owner",
    ownedByCurio: false,
    loadFitPending: false,
    workflowCategories: {},
    serverCategories: {},
    scenarios: [],
    scenarioSets: [],
    autoRun: false,
    renameDataflow: () => false,
    updateDataflowCategories: () => {},
    setScenarios: () => {},
    setAutoRun: () => {},
    saveDataflow: async () => ({ id: "", created: false }),
    saveDashboardLayout: async () => {},
    saveCopy: async () => {},
    saveAsNewProject: async () => {},
    ensureProjectId: async () => null,
    recordOutputs: async () => ({ saved: false, failedNodeIds: [] }),
    loadProject: async () => {},
    loadSharedProject: async () => {},
    discardProject: () => {},
    markDirty: () => {},
    markNodeExecuted: () => {},
    markNodeStale: () => {},
    markNodeErrored: () => {},
    runAllNodes: () => {},
    playNodesUpTo: () => {},
    signalNodeExecDone: () => {},
    isRunActive: false,
    serverRunActive: false,
    dashboardStopped: null,
    dashboardDownloads: {},
    cancelRun: () => {},
    attachLatestRun: async () => {},
    autoRunAvailable: false,
    requestAutoRun: () => {},
    runDownstream: () => {},
    defaultSaveOutputDataset: false,
    setDefaultSaveOutputDataset: () => {},

    canvasView: "canvas",
    setCanvasView: () => {},
    notebookOn: false,
    notebookContentHeight: 0,
    setNotebookPane: () => {},
    registerNotebookScroller: () => {},
    revealNodes: () => false,
});

export const useFlowContext = () => {
    const context = useContext(FlowContext);

    if (!context) {
        throw new Error("useFlowContext must be used within a FlowProvider");
    }

    return context;
};
