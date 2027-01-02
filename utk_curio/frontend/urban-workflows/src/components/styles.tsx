import React, { ReactNode, useCallback, useContext, useState, useEffect, useMemo, useRef } from "react";
import clsx from "clsx";
import CSS from "csstype";

import { useFlowContext } from "../providers/FlowProvider";
import { useNotebookViewContext } from "../providers/flow/notebookViewContext";
import { NodeRemoveChange, useReactFlow, useStore } from "reactflow";

import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useToastContext } from "../providers/ToastProvider";
import {
    useDatasetDetails,
    viewDatasetDetailsToast,
} from "./datasets/catalog/datasetDetailsContext";
import { resolveNodeDisplayLabel } from "../utils/palettePackageFactoryDraft";
import { colorForCategory } from "../constants/nodeCategoryPalette";
import type { CanvasTemplateConfig } from "../utils/canvasTemplateConfig";
import { nodeSummary, readCanvasTemplateConfig } from "../utils/canvasTemplateConfig";
import { HeaderIconButton } from "./HeaderIconButton";
import { useTooltipContent } from "./tooltip/useTooltipContent";
import {
    EditableNodeHeaderLabel,
    NodeSaveAsModal,
    NodeTemplateConfigModal,
    PackageMetaHeader,
} from "./packages/editing";
import { faEllipsis, faTriangleExclamation } from "@fortawesome/free-solid-svg-icons";
import {
    DEFAULT_NODE_HEIGHT,
    DEFAULT_NODE_WIDTH,
    MIN_NODE_HEIGHT,
    MIN_NODE_WIDTH,
    MINIMIZED_NODE_HEIGHT,
    MINIMIZED_NODE_MIN_HEIGHT,
    MINIMIZED_NODE_MIN_WIDTH,
    MINIMIZED_NODE_WIDTH,
    SupportedType,
} from "../constants";
import { clampNodeBox, minimizedChipBox } from "../utils/nodeBoxSize";
import { modelTypeOfPackage, tryGetNodeDescriptor } from "../registry";
import { BUILTIN_PACKAGE_ID } from "../registry/packageKeys";
import { NodeCategory, NodeTemplateId } from "../registry/types";
import {
    applyDatasetToNodeData,
    applyDatasetToWidget,
    canApplyDatasetToNode,
    hasDatasetDrag,
    isWidgetLoaderCode,
    readDatasetDragPayload,
    shownFormat,
    widgetLoaderCode,
    type DatasetDragPayload,
    type DatasetFormat,
} from "../services/datasetCatalog";
import { datasetWidgetBindings, datasetWidgetReadBy, pickedDropRefusal } from "../utils/widgets/datasetWidgets";
import { DatasetWidgetContext, type DatasetWidgetNode } from "./editing/widgets/datasetWidgetContext";
import { hasFileDrag, useDataFileImport } from "./datasets/useDataFileImport";
import { useAskTheOwner } from "./datasets/useAskTheOwner";
import { useAskForPackage } from "./packages/useAskForPackage";
import { packageStarterCode } from "../adapters/node/packageNodeBehavior";
import {
    applyModelToNodeData,
    canApplyModelToNode,
    hasModelDrag,
    modelDropRequest,
    modelSwapRefusal,
    nodeModelType,
    readModelDragPayload,
} from "../services/packages/modelApplication";
import { useStarterContext } from "../providers/StarterProvider";
import { useCode } from "../hook/useCode";
import { ICodeData } from "types";
import { NodeHeader } from "./nodes/NodeHeader";
import { ChipIcon } from "./nodes/NodeIconTile";
import { NodeMenu, type NodeMenuAt } from "./nodes/NodeMenu";
import { NoteSummary } from "./notes/NoteSummary";
import { NodeCaption } from "./nodes/NodeCaption";
import { NodeSummary, WhenFar } from "./nodes/NodeSummary";
import { useHeldWhole } from "./nodes/useHeldWhole";
import { NodeResizeHandle } from "./nodes/NodeResizeHandle";
import { TAB_WORDS_FROM_PX, useHeaderFit } from "./nodes/useHeaderFit";
import { useGraphEditGates } from "../hook/useGraphEditGates";
import { useSharedView } from "../hook/useSharedView";
import { NodeHeaderSlotContext, NodeHeaderTabsContext, type NodeEditorHandle } from "./editing/nodeHeaderSlot";
import { resolveSaveOutputDataset, showsSaveOutputToggle } from "../utils/saveOutputDataset";
import { loadsData } from "../registry/declaredNodes";
import { artifactDataType } from "../services/datasetCatalog/loaderProfile";
import { givesFact, loadedByNode, loadedFacts, settingFacts } from "../utils/nodeFacts";
import { storeOutputFor } from "../utils/nodeRuntimeSummary";
import { isNoteType } from "../utils/nodeTitle";
import { nodeMark, nodeRunStatus, nodeRunError, nodeStatusWord } from "../utils/nodeRunStatus";
import { CanvasLevelContext, useSized } from "../providers/flow/canvasLevel";
import { hasNodeDescription } from "../utils/nodeDescription";
import { isNodeDragRegion } from "../utils/nodeDragRegion";
import { nodeTypeLine, nodeTypeTooltip } from "../utils/nodeTypeLine";
import { droppedDatasetSource, isDatasetPaletteNode } from "../services/datasetCatalog/datasetApplication";
import { DatasetMetaHeader } from "./datasets/DatasetMetaHeader";
import { useDatasetPalette } from "../providers/DatasetPaletteContext";
import { requestFor, useHeldEditorRequests } from "../services/editorRequests";


// Node Container
export const NodeContainer = ({
    data,
    children,
    nodeId,
    code,
    promptDescription,
    sendCodeToWidgets,
    output,
    nodeWidth,
    nodeHeight,
    cellBox,
    noContent,
    styles = {},
    disablePlay = false,
    storedResultOnly = false,
    isLoading = false,
    drawsPicture = false,
}: {
    data: any;
    children: ReactNode;
    nodeId: string;
    code?: string;
    promptDescription: any;
    user?: any;
    setOutputCallback: any;
    sendCodeToWidgets?: any;
    output?: ICodeData;
    nodeWidth?: number;
    nodeHeight?: number;
    /** The notebook cell's width and least height, only in the notebook view;
     *  the cell is otherwise as tall as its content. Kept apart from
     *  `nodeWidth`/`nodeHeight`, which feed the node's own size state: that
     *  state is the canvas size the node goes back to. */
    cellBox?: { width: number; minHeight: number };
    noContent?: boolean;
    styles?: CSS.Properties;
    handleType?: string;
    disablePlay?: boolean;
    /** Play never runs the node's code here (NodeRunControls). */
    storedResultOnly?: boolean;
    isLoading?: boolean;
    /** Its output is a chart, a map or images, which stay in sight zoomed out. */
    drawsPicture?: boolean;
}) => {
    const { showToast } = useToastContext();
    const { openDatasetDetails } = useDatasetDetails();
    const {
        applyRemoveChanges,
        setPinForDashboard,
        dashboardPins,
        allMinimized,
        setExpandStatus,
        updateDataNode,
        updateDefaultCode,
        acceptSuggestion,
        nodeExecStatus,
        playNodesUpTo,
        dashboardOn,
        dashboardLocked,
        markDirty,
        markNodeStale,
        requestAutoRun,
        defaultSaveOutputDataset,
        recordOutputsSoon,
        viewerMode,
        outputs,
    } = useFlowContext();
    // A notebook cell is never minimized or resized: its width comes from the
    // column and its height from its content, and the node's own size stays its
    // canvas size. An icon-only node keeps its chip, stretched to the column.
    const notebook = useNotebookViewContext();
    const notebookCell = notebook.on && !dashboardOn && !noContent;
    // A read-only canvas keeps every node at its size; only an owner resizes.
    const sizeLocked = useSharedView();
    const saveOutputDataset = resolveSaveOutputDataset(data, defaultSaveOutputDataset);
    // Nodes created from the dataset palette load an installed listing and can't
    // regenerate a dataset: they have a DATASET pill, and no Save output.
    const datasetPaletteNode = isDatasetPaletteNode(data);
    // Producer linkage: if this node generated an installed computed dataset, show
    // an OUTPUT chip linking to its palette row. Derived from the catalog (not
    // stamped) so it tracks install/uninstall. Such a node keeps its Save output.
    const { installedComputedByProducer: producerByNode, datasetsById } = useDatasetPalette();
    const producerDataset = producerByNode.get(nodeId);
    // A node a dataset was dropped onto reads it too, so it gets a DATASET
    // pill as well (#442), without becoming a palette node: saving stays on.
    const consumerSource = datasetPaletteNode
        ? (data.datasetSource ?? null)
        : droppedDatasetSource(data, (id) => datasetsById?.get(id));
    // What an invited editor asked the dataflow's owner to add: the node's
    // package, or a model dropped on it.
    const { requests: ownersRequests, viewer: requestViewer } = useHeldEditorRequests();
    // Whether this node is selected on the canvas — drives a more vibrant dataset
    // chip. Read reactively from the React Flow store so it updates on selection.
    const isNodeSelected = useStore((s) => !!s.nodeInternals.get(nodeId)?.selected);
    const { getNodes } = useReactFlow();
    // The starters feed tells a dataset drop whether the code is still its
    // template's starter. Nothing reads useCode; it is called so the node
    // keeps the hooks and the renders it had when it read it.
    const { getStarters } = useStarterContext();
    useCode();
    const [saveAsOpen, setSaveAsOpen] = useState(false);
    // On someone else's dataflow, what Node settings was given: the saved
    // package takes it, and the node stays as it is.
    const [saveAsSettings, setSaveAsSettings] = useState<React.ComponentProps<typeof NodeSaveAsModal>["settings"]>();
    const [configOpen, setConfigOpen] = useState(false);
    const [pinnedToDashboard, setPinnedToDashboard] = useState<boolean>(!!dashboardPins[nodeId]);
    const [, setExpectedInputType] = useState(data.in);
    const [, setExpectedOutputType] = useState(data.out);
    // A node's warnings: the count names the icon, and the list is its tooltip.
    const warnings: string[] = Array.isArray(data.warnings) ? data.warnings : [];
    const warningsCount = `${warnings.length} warning${warnings.length === 1 ? "" : "s"}`;
    const warningsTooltip = useTooltipContent(
        warnings.length > 0 ? (
            <>
                <div className="curio-tooltip-muted">{warningsCount}</div>
                <ul style={{ margin: "4px 0 0", paddingLeft: "16px" }}>
                    {warnings.map((warning, index) => (
                        <li key={nodeId + "_warning_" + index}>{warning}</li>
                    ))}
                </ul>
            </>
        ) : null,
    );
    // Folded to its chip: the header's Minimize, or View > Minimize Nodes. The
    // fold is kept in the node's data, so a save writes it and a load brings it
    // back. Only the canvas folds a node; a dashboard tile shows it whole.
    // Icon-only nodes (manifest `containerStyle.noContent: true`) are always
    // minimized: they have no body to expand and the 50×180 footprint is their
    // default render. (Spatial Join left this set in #262, when it gained a body
    // with the polygon-property control.)
    const minimized = !!noContent || (data.minimized === true && !dashboardOn);
    // A node with content starts at the size the mount clamp below gives it, so
    // its first render is already its final size: the canvas measures that
    // render for its load fit (#683). An icon-only node keeps its own footprint,
    // and a minimized node starts as its chip.
    const [currentNodeWidth, setCurrentNodeWidth] = useState<number | undefined>(
        () => (noContent ? nodeWidth : minimized ? MINIMIZED_NODE_WIDTH : clampNodeBox(nodeWidth, nodeHeight).width)
    );
    const [currentNodeHeight, setCurrentNodeHeight] = useState<number | undefined>(
        () => (noContent ? nodeHeight : minimized ? MINIMIZED_NODE_HEIGHT : clampNodeBox(nodeWidth, nodeHeight).height)
    );
    /** Fold the node to its chip, or open it, in its data, where a save reads it. */
    const setMinimized = (next: boolean) => {
        if (noContent) return;
        // The live data, not the captured `data`, as keepBoxSize reads it.
        const liveData = getNodes().find((n) => n.id === nodeId)?.data ?? data;
        if ((liveData.minimized === true) === next) return;
        updateDataNode(nodeId, { ...liveData, minimized: next || undefined });
        // A read-only canvas has nothing to save.
        if (!sizeLocked) markDirty();
    };
    // The chip's own size, which its corner handle sets (#1235): apart from the
    // size the node opens back to, so resizing one never touches the other.
    const [chipBox, setChipBox] = useState(() => minimizedChipBox(data));
    useEffect(() => {
        setChipBox(minimizedChipBox({ minimizedWidth: data.minimizedWidth, minimizedHeight: data.minimizedHeight }));
    }, [data.minimizedWidth, data.minimizedHeight]);
    // Whether the pointer is over the chip, whose menu button an icon-only node
    // shows then: it has no header to hold one.
    const [chipHovered, setChipHovered] = useState(false);
    const shownMinimized = minimized && !notebookCell;
    const boxWidth = notebookCell && cellBox ? cellBox.width : currentNodeWidth;
    // The cell's box: as tall as its content, never shorter than its dots need.
    const cellBoxStyle: CSS.Properties = notebookCell
        ? { height: "auto", minHeight: `${cellBox?.minHeight ?? 0}px` }
        : { height: currentNodeHeight + "px" };

    useEffect(() => {
        if (nodeWidth !== undefined) {
            setCurrentNodeWidth(nodeWidth);
        }
    }, [nodeWidth]);

    useEffect(() => {
        if (nodeHeight !== undefined) {
            setCurrentNodeHeight(nodeHeight);
        }
    }, [nodeHeight]);

    useEffect(() => {

        if(data.output != undefined && data.output.code == 'success'){
            setExpectedOutputType(data.output.outputType);
        }

        if(data.input != undefined && data.input != ""){
            try {
                let parsed_input = typeof data.input === 'string' ? JSON.parse(data.input) : data.input;

                let dataType = parsed_input.dataType;
                
                if(dataType == 'int' || dataType == 'str' || dataType == 'float' || dataType == 'bool')
                    setExpectedInputType(SupportedType.VALUE)
                else if(dataType == 'list')
                    setExpectedInputType(SupportedType.LIST)
                else if(dataType == 'dict')
                    setExpectedInputType(SupportedType.JSON)
                else if(dataType == 'dataframe')
                    setExpectedInputType(SupportedType.DATAFRAME)
                else if(dataType == 'geodataframe')
                    setExpectedInputType(SupportedType.GEODATAFRAME)
                else if(dataType == 'raster')
                    setExpectedInputType(SupportedType.RASTER)
                else if(dataType == 'outputs')
                    setExpectedInputType("MULTIPLE")

            } catch (error) {
                console.error("Invalid input type", error);
            }
        }

    }, [data.output, data.input]);

    // View > Minimize Nodes and Expand Nodes fold or open every node. Only a
    // press does: a node that mounts, as on a load, keeps the fold it was saved
    // with.
    const allMinimizedSeen = useRef(allMinimized);
    useEffect(() => {
        if (allMinimizedSeen.current === allMinimized) return;
        allMinimizedSeen.current = allMinimized;
        setMinimized(allMinimized > 0);
    }, [allMinimized]);

    useEffect(() => {
        if (!noContent) {
            if (minimized) {
                setCurrentNodeWidth(MINIMIZED_NODE_WIDTH);
                setCurrentNodeHeight(MINIMIZED_NODE_HEIGHT);
            } else {
                // Opened at the size it was folded from, as the mount clamp
                // sizes it: a size under the least, as a chip resized before
                // #1235 saved (0x0), opens at the default.
                const opened = clampNodeBox(nodeWidth, nodeHeight);
                setCurrentNodeWidth(opened.width);
                setCurrentNodeHeight(opened.height);
            }

            if(!minimized)
                setExpandStatus("expanded");
        }

    }, [minimized]);

    useEffect(() => {
        // A minimized node keeps its chip; opening it sizes it.
        if (noContent || minimized) return;

        if (nodeWidth == undefined || nodeWidth < MIN_NODE_WIDTH) {
            setCurrentNodeWidth(DEFAULT_NODE_WIDTH);
        }

        if (nodeHeight == undefined || nodeHeight < MIN_NODE_HEIGHT) {
            setCurrentNodeHeight(DEFAULT_NODE_HEIGHT);
        }
    }, []);

    // The corner handle (NodeResizeHandle) sizes the box as it is dragged.
    const resizeBox = (width: number, height: number) => {
        setCurrentNodeWidth(width);
        setCurrentNodeHeight(height);
    };

    // A chip's handle sizes the chip, and its release keeps that size in the
    // node's data, where a save reads it.
    const resizeChip = (width: number, height: number) => setChipBox({ width, height });
    const keepChipSize = (width: number, height: number) => {
        const liveData = getNodes().find((n) => n.id === nodeId)?.data ?? data;
        if (liveData.minimizedWidth === width && liveData.minimizedHeight === height) return;
        updateDataNode(nodeId, { ...liveData, minimizedWidth: width, minimizedHeight: height });
        markDirty();
    };

    // The size the drag ends at goes into the node's data.
    const keepBoxSize = (newWidth: number, newHeight: number) => {
        // Read the live node data instead of the closure-captured `data`,
        // which can be stale (e.g. captured before upstream `input` flowed
        // in) and would overwrite live fields when spread back.
        const liveData = getNodes().find((n) => n.id === nodeId)?.data ?? data;
        if (dashboardOn) {
            if (liveData.dashboardWidth !== newWidth || liveData.dashboardHeight !== newHeight) {
                updateDataNode(nodeId, {
                    ...liveData,
                    dashboardWidth: newWidth,
                    dashboardHeight: newHeight,
                });
                // Tile geometry is saved state, so resizing one is an edit.
                markDirty();
            }
        } else {
            if (liveData.nodeWidth !== newWidth || liveData.nodeHeight !== newHeight) {
                updateDataNode(nodeId, {
                    ...liveData,
                    nodeWidth: newWidth,
                    nodeHeight: newHeight,
                });
            }
        }
    };

    // const handleCloseMenu = () => {
    //     setShowMenu(false);
    //     document.removeEventListener("click", handleCloseMenu);
    // };

    const onDelete = () => {
        const change: NodeRemoveChange = {
            id: nodeId,
            type: "remove",
        };

        // onNodesChange([change]);
        applyRemoveChanges([change]);
    };

    useEffect(() => {
        setPinnedToDashboard(!!dashboardPins[nodeId]);
    }, [dashboardPins[nodeId]]);

    const updatePin = (nodeId: string, value: boolean) => {
        setPinnedToDashboard(!value);
        setPinForDashboard(nodeId, !value);
    };

    const packageDescriptor = tryGetNodeDescriptor(data.nodeType as NodeTemplateId);
    const headerKindLabel = resolveNodeDisplayLabel(data);
    // The node's type, whatever it is called: the line under its name, and
    // what its icon says.
    const typeLabel = resolveNodeDisplayLabel({ ...data, title: undefined });
    const typeLine = nodeTypeLine(headerKindLabel, typeLabel, packageDescriptor);
    const typeTooltip = nodeTypeTooltip(typeLabel, packageDescriptor);
    const hasPackageMetaHeader = packageDescriptor?.source === "package" && !!packageDescriptor.package;
    const accent = colorForCategory(packageDescriptor?.category);
    const suggestionActive = data.suggestionType != "none" && data.suggestionType != undefined;
    const itsPackage = packageDescriptor?.package;
    const packageRequest = itsPackage && itsPackage.packageId !== BUILTIN_PACKAGE_ID
        ? requestFor(ownersRequests, { dirName: `${itsPackage.packageId}@${itsPackage.major}`, nodeId })
        : undefined;
    const lastResult = storeOutputFor(outputs, nodeId);
    const givenType = artifactDataType(lastResult) ?? (output?.code === "success" ? output.outputType : null);
    // What it loads, of a node that loads data: a badge on its icon, and its summary.
    const loadsSome = loadsData(data.nodeType);
    const liveCode = code ?? data.code ?? data.defaultCode;
    const widgetsKey = loadsSome ? JSON.stringify([data.widgets ?? null, data.datasetWidgets ?? null]) : "";
    const loads = useMemo(() => loadsSome ? loadedByNode(data, liveCode, {
        dataset: (id) => {
            const listed = datasetsById?.get(id);
            return listed && { title: listed.title, format: listed.formatGuessed ? undefined : listed.format };
        },
        ran: givenType,
        gives: packageDescriptor?.outputPorts.flatMap((port) => port.types),
    }) : undefined,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [loadsSome, widgetsKey, liveCode, datasetsById, givenType, packageDescriptor]);
    const executed = nodeExecStatus[nodeId] === "executed";
    const canPlay = sendCodeToWidgets != undefined && !disablePlay;
    const stale = nodeExecStatus[nodeId] === "stale";
    const run = sendCodeToWidgets != undefined ? {
        disablePlay: !!disablePlay,
        storedResultOnly,
        isLoading: isLoading || nodeRunStatus(output) === "running",
        output,
        stale,
        onPlay: (fresh: boolean) => playNodesUpTo(data.nodeId, { fresh }),
    } : undefined;
    const graphEdits = useGraphEditGates();
    // The name is its field, from the header's pencil or the node's menu: in the
    // node itself, or in what stood for it when it began (NodeSummary), where it
    // stays whatever the zoom does.
    const [renaming, setRenaming] = useState<false | "node" | "summary">(false);
    // The header holds Play, the node's icon and name, the pills, the status
    // and the tools, on the canvas and in a notebook cell alike.
    const nodeHeaderBandPx = 36;
    // Where the header holds the editor's tab switchers, and what the node's
    // menu asks of that editor (nodeHeaderSlot).
    const [tabSlot, setTabSlot] = useState<HTMLElement | null>(null);
    const editorHandle = useRef<NodeEditorHandle | null>(null);
    // A narrow node shows its name before its whole pills and its tools
    // (useHeaderFit). The key names what its header holds.
    const [header, setHeader] = useState<HTMLElement | null>(null);
    const wideEnoughForWords = (boxWidth ?? 0) >= TAB_WORDS_FROM_PX;
    const fit = useHeaderFit(
        header,
        [
            headerKindLabel, canPlay, wideEnoughForWords,
            !!packageRequest, !!consumerSource, !!producerDataset, pinnedToDashboard,
            !!consumerSource && !!requestFor(ownersRequests, { datasetId: consumerSource.datasetId }),
        ].join("|"),
    );
    const tabWords = wideEnoughForWords && !fit.tabIcons;
    // The pane its editor shows, which is the node's picture when it draws one.
    const [shownTab, setShownTab] = useState<string | null>(null);
    const headerTabs = useMemo(() => ({ words: tabWords, editor: editorHandle, shown: setShownTab }), [tabWords]);
    // Empty or failed, it has a summary, which says so; one drawn again keeps its picture.
    const drew = useRef(false);
    if (output?.code !== "exec") drew.current = output?.code === "success";
    const showsOutput = shownTab === "output" || packageDescriptor?.editor === "none";
    const inPicture = drawsPicture && showsOutput && drew.current;

    // The node's menu, from "..." in its header or a right-click, with what its
    // editor had for it then.
    const [menu, setMenu] = useState<{ at: NodeMenuAt; node: HTMLElement; editor: NodeEditorHandle | null } | null>(null);
    const closeMenu = useCallback(() => setMenu(null), []);
    useEffect(closeMenu, [shownMinimized, closeMenu]);
    const openMenu = (at: NodeMenuAt, node: HTMLElement | null) => {
        if (node) setMenu({ at, node, editor: editorHandle.current });
    };
    const chooseInMenu = (id: string) => {
        if (id === "run") playNodesUpTo(data.nodeId, { fresh: false });
        else if (id === "rename") setRenaming(level.far() && !held && !shownMinimized ? "summary" : "node");
        else if (id === "settings") setConfigOpen(true);
        else if (id === "about") promptDescription();
        else if (id === "provenance") editorHandle.current?.openProvenance?.();
        else if (id === "save") setSaveOutput(!saveOutputDataset);
        else if (id === "pin") updatePin(nodeId, pinnedToDashboard);
        else if (id === "fold") setMinimized(!shownMinimized);
        else if (id === "delete") onDelete();
        else if (id.startsWith("tab:")) editorHandle.current?.showTab(id.slice("tab:".length));
    };
    // A right-click asks for the menu where a press drags the node, and on
    // Play. Editors, fields, charts and maps keep their own.
    const askForMenu = (event: React.MouseEvent<HTMLElement>) => {
        const node = event.currentTarget;
        const onPlay = event.target instanceof Element && event.target.closest(".curio-node-play") !== null;
        if (dashboardOn || !(onPlay || isNodeDragRegion(event.target, node))) return;
        event.preventDefault();
        openMenu({ x: event.clientX }, node);
    };
    const setSaveOutput = (next: boolean) => {
        updateDataNode(nodeId, { ...data, saveOutputDataset: next });
        // The output the node holds goes to the Data Catalog once its Save
        // is on, and its recorded output goes once it is off.
        recordOutputsSoon?.();
    };
    const rename = (label: string) => updateDataNode(nodeId, { ...data, title: label });
    // What stands for it zoomed out says: over its card, or over its picture.
    const standIn = {
        descriptor: packageDescriptor,
        name: headerKindLabel,
        typeLine,
        typeTooltip,
        mark: nodeMark(output, executed, stale),
        renaming: renaming === "summary",
        onRename: rename,
        onRenamed: () => setRenaming(false),
    };
    // A dashboard tile's title band: narrower than the canvas header, and the
    // only thing on the tile that can be dragged while the layout is unlocked.
    const dashboardTitleBandPx = 28;

    // --- Dataset drag-and-drop via capture-phase native listeners ---
    // Monaco editor installs its own native dragover/drop handlers that call
    // stopPropagation() before React's event delegation layer runs. Using
    // capture-phase listeners lets us intercept the event *before* Monaco.
    const resizableRef = useRef<HTMLDivElement>(null);
    // Zoomed out, the node gives way to its summary, unless somebody is in it.
    const level = useContext(CanvasLevelContext);
    const held = useHeldWhole(resizableRef);
    useSized(resizableRef);
    const chipRef = useRef<HTMLDivElement>(null);
    const chipMenuButton = useRef<HTMLButtonElement>(null);

    // Whether a file or a dataset this node takes is dragged over it, which
    // its dataset widget shows.
    const [dropping, setDropping] = useState(false);
    const importDataFile = useDataFileImport();
    const askTheOwner = useAskTheOwner();
    const askForPackage = useAskForPackage();

    // A dataset reaching this node, dropped as a Data Catalog card or as a
    // file it has just imported: it sets the dataset widget the node's code
    // reads, or, on a node with none, its loader goes into the code.
    // A node whose Data an input picks (`options.pickedBy`) takes no drop:
    // what that input holds says which dataset it loads, and a drop would
    // say another. Refused with why, before a file is imported for it.
    const pickedRefusalRef = useRef<() => string | null>(() => null);
    pickedRefusalRef.current = () => {
        const current = getNodes().find((node) => node.id === nodeId)?.data ?? data;
        return pickedDropRefusal(current.widgets, code ?? current.code ?? current.defaultCode);
    };
    const takeDatasetRef = useRef<(dataset: DatasetDragPayload) => void>(() => {});
    takeDatasetRef.current = (dataset: DatasetDragPayload) => {
        const refused = pickedRefusalRef.current();
        if (refused) {
            showToast(refused, "warning");
            return;
        }
        // The node as it is now: an import may have taken a while.
        const current = getNodes().find((node) => node.id === nodeId)?.data ?? data;
        const live = code ?? current.code ?? current.defaultCode;
        const widget = datasetWidgetReadBy(current.widgets, live);
        if (widget) {
            const next = applyDatasetToWidget(current, widget.name, dataset);
            // While its code is one a drop wrote from the template's starter,
            // it becomes the one for this dataset: what an ONNX model or a
            // NetCDF file loads cannot leave the node, so its loader keeps the
            // value in the code, and a GeoTIFF's names its bounds.
            const starter = packageStarterCode(tryGetNodeDescriptor(current.nodeType), getStarters);
            const written = starter !== undefined && isWidgetLoaderCode(live, widget.name, starter)
                ? widgetLoaderCode(dataset, widget.name, starter)
                : undefined;
            const rewrite = written !== undefined && written !== live;
            updateDataNode(nodeId, rewrite ? { ...next, code: written, defaultCode: written } : next);
            // The editor takes the new code as content that arrived whole and
            // primes the widgets with it (CodeEditor). Sent as a run's code
            // here, it was resolved before the node held the dataset, and an
            // empty Data failed the node.
            if (rewrite) updateDefaultCode(nodeId, written);
            // As a value set in the Widgets tab: out of date, and run when
            // automatic runs are on.
            markNodeStale?.(nodeId);
            markDirty();
            requestAutoRun?.([nodeId]);
        } else {
            const applied = applyDatasetToNodeData(current, live, dataset);
            updateDataNode(nodeId, applied.data);
            updateDefaultCode(nodeId, applied.code);
            sendCodeToWidgets?.(applied.code);
            markDirty();
        }
        showToast(
            `Applied ${dataset.title} to this node.`,
            "success",
            viewDatasetDetailsToast(openDatasetDetails, dataset.datasetId),
        );
    };
    // Files from the computer, dropped on the node or chosen in its dataset
    // widget: imported and added to the dataflow, then taken as a card is.
    const takeFilesRef = useRef<(files: File[]) => void>(() => {});
    takeFilesRef.current = (files: File[]) => {
        const refused = pickedRefusalRef.current();
        if (refused) {
            showToast(refused, "warning");
            return;
        }
        void importDataFile(files).then((dataset) => {
            if (dataset) takeDatasetRef.current(dataset);
        });
    };

    // Keep a ref to the handler so the capture listener always uses the latest
    // closure values (data, code, etc.) without needing to re-register.
    const datasetDropHandlerRef = useRef<(e: DragEvent) => void>(() => {});
    datasetDropHandlerRef.current = (e: DragEvent) => {
        if (!e.dataTransfer) return;
        if (hasFileDrag(e.dataTransfer)) {
            // A node that takes no dataset leaves the file to the canvas.
            if (!canTakeFilesRef.current) return;
            e.preventDefault();
            e.stopPropagation();
            takeFilesRef.current(Array.from(e.dataTransfer.files || []));
            return;
        }
        const dataset = readDatasetDragPayload(e.dataTransfer);
        if (!dataset) return;
        if (!canApplyDatasetToNode(data)) {
            // Let the event bubble to the canvas drop target.
            return;
        }
        e.preventDefault();
        e.stopPropagation();
        takeDatasetRef.current(dataset);
        // On the owner's dataflow, an invited editor's card of his own Data
        // Catalog asks her to add it, as his drop on the canvas does.
        if (askTheOwner) void askTheOwner(dataset, { nodeId });
    };
    const canApplyRef = useRef(false);
    canApplyRef.current = canApplyDatasetToNode(data);
    // A read-only canvas adds nothing to the dataflow.
    const canTakeFilesRef = useRef(false);
    canTakeFilesRef.current = canApplyRef.current && !sizeLocked && !dashboardOn;

    // --- Model drag-and-drop, through the same capture-phase listeners ---
    // A model goes only onto a node whose code calls `curio_load_model("...")`,
    // and only in place of a model of its own type, both types known. Every
    // other node still takes the drop, so it can say why nothing changed rather
    // than letting the drop fall through to the canvas, which would make the
    // model's own node.
    const modelDropHandlerRef = useRef<(e: DragEvent) => void>(() => {});
    modelDropHandlerRef.current = (e: DragEvent) => {
        if (!e.dataTransfer) return;
        const model = readModelDragPayload(e.dataTransfer);
        if (!model) return;
        e.preventDefault();
        e.stopPropagation();
        // The editor's live text, which can be ahead of `data.code`.
        const live = { ...data, code: code ?? data.code ?? data.defaultCode };
        if (!canApplyModelToNode(live)) {
            showToast("This node does not run a model", "warning");
            return;
        }
        // The type of model the node runs: the model its code names, else the
        // model package the node comes from. Refused when it or the dropped
        // model's type is unknown, or the two differ.
        const ownType = tryGetNodeDescriptor(data.nodeType as NodeTemplateId)?.package?.modelType;
        const refused = modelSwapRefusal(nodeModelType(live, modelTypeOfPackage, ownType), model);
        if (refused) {
            showToast(refused, "warning");
            return;
        }
        const applied = applyModelToNodeData(live, model);
        updateDataNode(nodeId, applied);
        updateDefaultCode(nodeId, applied.code);
        sendCodeToWidgets?.(applied.code);
        markDirty();
        showToast(`Model set to ${model.name}`, "success");
        // On the owner's dataflow, an invited editor's model asks her to add
        // it, unless her dataflow has it: the node waits for her review.
        const asked = askForPackage ? modelDropRequest(e.dataTransfer) : null;
        if (askForPackage && asked) void askForPackage(asked, { nodeId });
    };

    useEffect(() => {
        const el = resizableRef.current;
        if (!el) return;

        const handleDragOver = (e: DragEvent) => {
            if (!e.dataTransfer) return;
            // Accepted on every node, eligible or not: a refused dragover
            // cancels the drop, and the drop is what explains the refusal.
            if (hasModelDrag(e.dataTransfer)) {
                e.preventDefault();
                e.stopPropagation();
                e.dataTransfer.dropEffect = "copy";
                return;
            }
            if (hasFileDrag(e.dataTransfer)) {
                if (!canTakeFilesRef.current) return;
            } else {
                if (!hasDatasetDrag(e.dataTransfer)) return;
                if (!canApplyRef.current) return;
            }
            e.preventDefault();
            e.stopPropagation();
            e.dataTransfer.dropEffect = "copy";
            setDropping(true);
        };

        // Leaving the node, not moving between the elements inside it.
        const handleDragLeave = (e: DragEvent) => {
            const next = e.relatedTarget;
            if (next instanceof globalThis.Node && el.contains(next)) return;
            setDropping(false);
        };

        const handleDrop = (e: DragEvent) => {
            setDropping(false);
            if (e.dataTransfer && hasModelDrag(e.dataTransfer)) {
                modelDropHandlerRef.current(e);
                return;
            }
            datasetDropHandlerRef.current(e);
        };

        el.addEventListener("dragover", handleDragOver, true);
        el.addEventListener("dragleave", handleDragLeave, true);
        el.addEventListener("drop", handleDrop, true);
        return () => {
            el.removeEventListener("dragover", handleDragOver, true);
            el.removeEventListener("dragleave", handleDragLeave, true);
            el.removeEventListener("drop", handleDrop, true);
        };
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [nodeId]);

    // Keep React synthetic handlers as pass-throughs so the browser still
    // sees preventDefault() called (belt-and-suspenders).
    const onDatasetDragOver = (event: React.DragEvent<HTMLDivElement>) => {
        if (hasModelDrag(event.dataTransfer)) {
            event.preventDefault();
            event.stopPropagation();
            event.dataTransfer.dropEffect = "copy";
            return;
        }
        if (hasFileDrag(event.dataTransfer)) {
            if (!canTakeFilesRef.current) return;
        } else {
            if (!hasDatasetDrag(event.dataTransfer)) return;
            if (!canApplyDatasetToNode(data)) return;
        }
        event.preventDefault();
        event.stopPropagation();
        event.dataTransfer.dropEffect = "copy";
    };

    const onDatasetDrop = (event: React.DragEvent<HTMLDivElement>) => {
        // Primary handling is done by the capture-phase native listener above.
        // This synthetic handler is kept only to prevent browser default actions
        // (e.g. Monaco opening dropped file as text) for dataset, model and file
        // drags that the native listener already handled. A file the node does
        // not take goes on to the canvas.
        if (hasFileDrag(event.dataTransfer)) {
            if (!canTakeFilesRef.current) return;
        } else if (!hasDatasetDrag(event.dataTransfer) && !hasModelDrag(event.dataTransfer)) {
            return;
        }
        event.preventDefault();
        event.stopPropagation();
    };

    // What the node's dataset widgets read of it (editing/widgets/
    // datasetWidgetContext): the title and format of the dataset each holds,
    // the files Choose file picks, and whether a drop is over the node.
    const datasetWidgetsKey = JSON.stringify(data.datasetWidgets ?? null);
    const canTakeFiles = canTakeFilesRef.current;
    const datasetWidgetNode: DatasetWidgetNode = useMemo(() => {
        const bound = Object.values(datasetWidgetBindings(data));
        return {
            describe: (id: string) => {
                const listed = datasetsById?.get(id);
                const held = bound.find((one) => one.id === id) ?? listed;
                return held && {
                    title: held.title,
                    format: shownFormat({ format: held.format as DatasetFormat, collection: listed?.collection }),
                };
            },
            takeFiles: canTakeFiles ? (files: File[]) => takeFilesRef.current(files) : undefined,
            dropping,
        };
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [datasetWidgetsKey, datasetsById, canTakeFiles, dropping]);

    return (
        <>

            {/* <div 
                id={nodeId+"resizer"} 
                className={"resizer nowheel nodrag"} 
                style={{
                    ...((data.suggestionType != "none" && data.suggestionType != undefined) ? {pointerEvents: "none"} : {})
                }}>
            </div> */}
            
            {data.suggestionAcceptable ?
                <button 
                    style={
                        {...buttonAcceptSuggestion}
                    } 
                    onClick={() => {
                        acceptSuggestion(nodeId)
                    }}>
                        Accept Suggestion
                </button> :
                null
            }

            {/* Per-node warnings. `updateWarnings` maps them onto nodes from
                the spec and `useCode.loadTrill` round-trips them, so the data
                has never stopped flowing; the indicator was deleted along with
                the retired AI-mode chrome, which left the channel writing into
                nothing and a user with no way to see a flagged node. */}
            {!shownMinimized && Array.isArray(data.warnings) && data.warnings.length > 0 ? (
                <div
                    style={{
                        display: "flex",
                        flexDirection: "row",
                        position: "absolute",
                        bottom: "-45px",
                        right: "20px",
                        ...((data.suggestionType != "none" && data.suggestionType != undefined)
                            ? { opacity: "50%" }
                            : {}),
                    }}
                >
                    {/* The list shows in the Curio tooltip, which the card
                        does not clip and the canvas's zoom does not scale. */}
                    <span
                        {...warningsTooltip}
                        role="img"
                        aria-label={warningsCount}
                        style={{ display: "inline-flex" }}
                    >
                        <FontAwesomeIcon
                            style={{ fontSize: "24px", color: "#e8c548" }}
                            icon={faTriangleExclamation}
                        />
                    </span>
                </div>
            ) : null}

            {(!dashboardOn || !dashboardLocked) && !noContent && !notebookCell && (
                // A folded node's handle sizes its chip; the card is hidden.
                <NodeResizeHandle
                    nodeId={nodeId}
                    box={shownMinimized ? chipRef : resizableRef}
                    disabled={data.suggestionType != "none" && data.suggestionType != undefined}
                    {...(shownMinimized ? { minWidth: MINIMIZED_NODE_MIN_WIDTH, minHeight: MINIMIZED_NODE_MIN_HEIGHT } : {})}
                    onResize={shownMinimized ? resizeChip : resizeBox}
                    onResizeEnd={shownMinimized ? keepChipSize : keepBoxSize}
                />
            )}
            <div
                ref={resizableRef}
                id={nodeId + "resizable"}
                // A node's tools show while it is hovered or selected (Node.css);
                // a dashboard tile has none.
                className={dashboardOn ? "resizable" : clsx("resizable curio-node-card", {
                    "is-selected": isNodeSelected,
                    "has-menu": menu,
                    "is-highlighted": data.keywordHighlighted,
                })}
                data-curio-node-status={nodeRunStatus(output)}
                data-curio-node-error={nodeRunError(output)}
                data-curio-held={held ? "true" : undefined}
                data-curio-picture={inPicture ? "true" : undefined}
                onDragOver={onDatasetDragOver}
                onDrop={onDatasetDrop}
                onContextMenu={askForMenu}
                style={{
                    ...getNodeContainerStyles(data.nodeType, {
                        dashboardOn,
                        suggested: data.suggestionType != "none" && data.suggestionType != undefined,
                        acceptable: data.suggestionAcceptable,
                        category: packageDescriptor?.category,
                        notebookCell,
                        selected: isNodeSelected,
                    }),
                    ...styles,
                    // The color of its ring zoomed out (Node.css).
                    ["--curio-node-accent" as any]: accent,
                    width: boxWidth + "px",
                    ...cellBoxStyle,
                    // `.resizable` draws the browser's own resize grip, which
                    // the canvas covers with its resize handle; a cell has
                    // none, and nor does a read-only canvas's node, which keeps
                    // its size.
                    ...(notebookCell || sizeLocked ? { resize: "none" } : {}),
                    ...(shownMinimized ? { display: "none" } : {}),
                    ...((data.suggestionType != "none" && data.suggestionType != undefined) ? {opacity: 0.5, pointerEvents: "none"} : {}),
                    ...(data.keywordHighlighted ? {backgroundColor: "#1E1F23"} : {}),
                }}
            >
                {!noContent && dashboardOn ? (
                    <div
                        // Matches DASHBOARD_TILE_DRAG_HANDLE, which the dashboard
                        // page hands React Flow as the tile's ``dragHandle``. No
                        // ``nodrag`` here, deliberately: this band is the handle.
                        className="curio-dashboard-tile-handle"
                        data-tooltip={headerKindLabel}
                        style={{
                            display: "flex",
                            alignItems: "center",
                            height: `${dashboardTitleBandPx}px`,
                            marginBottom: "1px",
                            padding: "0 4px",
                            boxSizing: "border-box",
                            width: "100%",
                            flexShrink: 0,
                            fontSize: "13px",
                            fontWeight: 600,
                            color: "var(--curio-text-primary)",
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            cursor: dashboardLocked ? "default" : "grab",
                        }}
                    >
                        {headerKindLabel}
                    </div>
                ) : null}

                {!noContent && !dashboardOn ? (
                    <NodeHeader
                        headerRef={setHeader}
                        fit={fit}
                        descriptor={packageDescriptor}
                        name={headerKindLabel}
                        typeLine={typeLine}
                        typeTooltip={typeTooltip}
                        run={run}
                        executed={executed}
                        mark={standIn.mark}
                        dataType={loads?.dataType}
                        // Any node's name can be changed on a canvas that is
                        // not read-only.
                        onRename={!sizeLocked && !suggestionActive ? rename : undefined}
                        renaming={renaming === "node" && !shownMinimized}
                        onRenaming={(on) => setRenaming(on ? "node" : false)}
                        pills={packageRequest || consumerSource || producerDataset ? (
                            // Independent of each other: any combination may render.
                            <>
                                {packageRequest ? (
                                    <PackageMetaHeader
                                        descriptor={{ id: packageDescriptor!.id, package: packageDescriptor!.package! }}
                                        request={packageRequest}
                                        viewer={requestViewer}
                                        suggestionActive={suggestionActive}
                                    />
                                ) : null}
                                {consumerSource ? (
                                    <DatasetMetaHeader
                                        source={consumerSource}
                                        variant="consumer"
                                        selected={isNodeSelected}
                                        suggestionActive={suggestionActive}
                                        compact={fit.pillsCompact}
                                    />
                                ) : null}
                                {producerDataset ? (
                                    <DatasetMetaHeader
                                        source={{
                                            datasetId: producerDataset.id,
                                            title: producerDataset.title,
                                            format: producerDataset.format,
                                            origin: producerDataset.origin,
                                        }}
                                        variant="producer"
                                        selected={isNodeSelected}
                                        suggestionActive={suggestionActive}
                                        compact={fit.pillsCompact}
                                    />
                                ) : null}
                            </>
                        ) : undefined}
                        pinned={pinnedToDashboard}
                        tabSlotRef={setTabSlot}
                        // A notebook cell keeps its size.
                        onMinimize={notebookCell ? undefined : () => setMinimized(true)}
                        menuOpen={menu !== null}
                        onMenu={(button) => (menu ? closeMenu() : openMenu({ opener: button }, resizableRef.current))}
                        onDelete={onDelete}
                        inert={suggestionActive}
                        keywordHighlighted={!!data.keywordHighlighted}
                    />
                ) : null}

                <div className="curio-node-body" style={{
                    // A notebook cell's body is as tall as what it holds; on
                    // the canvas the body fills the node under its header.
                    height: notebookCell ? "auto" : `calc(100% - ${dashboardOn ? dashboardTitleBandPx : nodeHeaderBandPx}px)`,
                    width: "calc(100% - 30px)",
                    marginLeft: "auto",
                    marginRight: "auto",
                    ...(notebookCell ? { paddingBottom: "8px" } : {}),
                }}>
                    <NodeHeaderSlotContext.Provider value={dashboardOn ? null : tabSlot}>
                        <NodeHeaderTabsContext.Provider value={dashboardOn ? null : headerTabs}>
                            <DatasetWidgetContext.Provider value={datasetWidgetNode}>
                                {children}
                            </DatasetWidgetContext.Provider>
                        </NodeHeaderTabsContext.Provider>
                    </NodeHeaderSlotContext.Provider>
                </div>

                {!noContent && !dashboardOn && !shownMinimized ? (
                    <WhenFar always={renaming === "summary"}>
                        {held ? null : inPicture ? (
                            <NodeCaption {...standIn} nodeId={nodeId} />
                        ) : isNoteType(data.nodeType) ? (
                            <NoteSummary {...standIn} nodeId={nodeId} data={data} />
                        ) : (
                            <NodeSummary
                                {...standIn}
                                loads={loads}
                                does={loads ? undefined : nodeSummary(data, packageDescriptor)}
                                facts={() => loads
                                    ? loadedFacts(loads)
                                    : [...settingFacts(data.widgets), givesFact(givenType)].filter((fact): fact is string => fact !== null)}
                                status={nodeStatusWord(output, stale) ?? (canPlay ? { text: "Not run yet", tone: "quiet" } : null)}
                                run={canPlay ? run : undefined}
                            />
                        )}
                    </WhenFar>
                ) : null}
            </div>

            {shownMinimized ? (
                <div
                    ref={chipRef}
                    className="curio-node-chip"
                    onMouseEnter={() => setChipHovered(true)}
                    onMouseLeave={() => setChipHovered(false)}
                    onContextMenu={askForMenu}
                    style={{
                        // The node's card, folded: the same hairline and
                        // stripe, radius and soft shadow, and the same ring
                        // once it is selected.
                        ...getNodeContainerStyles(data.nodeType, {
                            category: packageDescriptor?.category,
                            selected: isNodeSelected,
                        }),
                        // An icon-only node in the notebook view is a chip
                        // stretched to the column, as tall as its dots need.
                        // A folded node's chip is the size its handle left it.
                        width: (cellBox?.width ?? (noContent ? currentNodeWidth : chipBox.width)) + "px",
                        height: (cellBox ? Math.max(cellBox.minHeight, MINIMIZED_NODE_HEIGHT) : noContent ? currentNodeHeight : chipBox.height) + "px",
                        boxSizing: "border-box",
                        // A folded node shows its icon and its name over its
                        // type, from the left; an icon-only node, its icon.
                        padding: noContent ? "5px" : `${CHIP_PADDING_Y}px 9px`,
                        justifyContent: noContent ? "center" : "flex-start",
                        gap: "9px",
                        display: "flex",
                        alignItems: "center",
                        // Dark, as the open card is, so the highlighted icon
                        // and title read.
                        ...(data.keywordHighlighted ? {backgroundColor: "#1E1F23"} : {}),
                        ...((data.suggestionType != "none" && data.suggestionType != undefined) ? {pointerEvents: "none"} : {})
                    }}
                    onClick={() => {
                        // A press in the name's field that ends on the chip is the field's.
                        if (!noContent && renaming === false) {
                            const opened = clampNodeBox(nodeWidth, nodeHeight);
                            setCurrentNodeWidth(opened.width);
                            setCurrentNodeHeight(opened.height);
                            setMinimized(false);
                        }
                    }}
                >
                    <ChipIcon descriptor={packageDescriptor} tooltip={typeTooltip} mark={standIn.mark} dataType={loads?.dataType} />
                    {/* The name, wrapped to as many lines as the chip holds
                        over the type's one, and cut with an ellipsis after the
                        last, the whole name on hover. A click on it opens the
                        node, as on the rest of the chip. */}
                    {!noContent ? (
                        <EditableNodeHeaderLabel
                            displayLabel={headerKindLabel}
                            typeLine={typeLine}
                            typeTooltip={typeTooltip}
                            lines={Math.max(1, Math.floor(
                                (chipBox.height - 2 * CHIP_PADDING_Y - CHIP_TYPE_LINE_HEIGHT) / CHIP_TITLE_LINE_HEIGHT,
                            ))}
                            editing={renaming !== false}
                            onEditingChange={(on) => setRenaming(on ? "node" : false)}
                            onLabelCommit={rename}
                            keywordHighlighted={!!data.keywordHighlighted}
                        />
                    ) : null}
                    {/* An icon-only node never renders the header band, and can
                        never be opened to reach one, so its menu is here: what
                        it is (#225), and a way to remove one dropped by
                        mistake but the Delete key, which nothing on screen
                        suggests. Revealed on hover, so the 50x180 chip reads
                        the same at rest. */}
                    {noContent && !dashboardOn ? (
                        <span
                            style={{
                                position: "absolute",
                                top: "2px",
                                right: "2px",
                                display: "flex",
                                opacity: chipHovered || menu ? 1 : 0.35,
                                transition: "opacity 120ms ease",
                            }}
                        >
                            <HeaderIconButton
                                ref={chipMenuButton}
                                icon={faEllipsis}
                                title="Node menu"
                                aria-haspopup="menu"
                                aria-expanded={menu !== null}
                                onActivate={() => {
                                    if (menu) closeMenu();
                                    else if (chipMenuButton.current) openMenu({ opener: chipMenuButton.current }, chipRef.current);
                                }}
                            />
                        </span>
                    ) : null}
                </div>
            ) : null}

            {menu ? (
                <NodeMenu
                    node={menu.node}
                    at={menu.at}
                    descriptor={packageDescriptor}
                    rows={{
                        type: typeLabel,
                        run: canPlay,
                        rename: !sizeLocked && !noContent,
                        settings: hasPackageMetaHeader,
                        about: hasNodeDescription(packageDescriptor),
                        provenance: !!menu.editor?.openProvenance,
                        savesOutput: sendCodeToWidgets != undefined && showsSaveOutputToggle(data, !!disablePlay)
                            ? !!saveOutputDataset
                            : null,
                        pinned: pinnedToDashboard,
                        tabs: fit.tabsInMenu && !shownMinimized ? menu.editor?.tabs ?? [] : [],
                        fold: noContent || notebookCell ? null : shownMinimized ? "Open" : "Minimize",
                        delete: graphEdits.delete,
                    }}
                    onSelect={chooseInMenu}
                    onDismiss={closeMenu}
                />
            ) : null}

            {/* No maximize button: noContent nodes have no body to expand
                to. */}

            <NodeSaveAsModal
                show={saveAsOpen}
                nodeId={nodeId}
                settings={saveAsSettings}
                onClose={() => setSaveAsOpen(false)}
            />
            <NodeTemplateConfigModal
                show={configOpen}
                nodeId={nodeId}
                nodeType={data.nodeType}
                storedConfig={readCanvasTemplateConfig({ data })}
                storedLabel={data.title}
                templateCode={code ?? data.defaultCode ?? ""}
                onClose={() => setConfigOpen(false)}
                onSave={(config: CanvasTemplateConfig) => {
                    const settings = { title: config.label.trim() || undefined, packageTemplateConfig: config };
                    if (viewerMode === "shared") setSaveAsSettings(settings);
                    else updateDataNode(nodeId, { ...data, ...settings });
                    setConfigOpen(false);
                    setSaveAsOpen(true);
                }}
            />
        </>
    );
};

/** A canvas node's soft shadow: the one a raised Curio card carries. */
const NODE_CARD_SHADOW = "var(--curio-shadow-browse-card-raised)";
// A chip's padding above and below its words, and the height of each line of the
// name (EditableNodeHeaderLabel's `.labelTextWrapped`) and of its type's under
// it: how many lines a chip holds.
const CHIP_PADDING_Y = 4;
const CHIP_TITLE_LINE_HEIGHT = 16;
const CHIP_TYPE_LINE_HEIGHT = 14;

/** The node container's border and surface, resolved in one place.
 *
 * Longhands only, never the `border` shorthand. The two used to be layered: this
 * function supplied `borderLeft` and the inline style added `border` when
 * dashboard mode was on, so toggling it changed which of the two was present
 * between renders and React warned "Removing border borderLeft". The suggestion
 * state added `borderWidth`/`borderStyle`/`borderColor` on top, colliding with
 * the same shorthand. Deciding the whole border here removes the layering
 * instead of reordering it.
 */
export const getNodeContainerStyles = (
    _nodeType: string,
    state: {
        dashboardOn?: boolean;
        suggested?: boolean;
        acceptable?: boolean;
        /** The resolved descriptor's category, which tints its icon too. */
        category?: NodeCategory | null;
        /** The node is a notebook cell. */
        notebookCell?: boolean;
        /** The node is selected, which a canvas node and a notebook cell show with a ring. */
        selected?: boolean;
    } = {},
): CSS.Properties => {
    // Node border colour = node category, the same one the tile of its icon is
    // tinted in: the resolved descriptor's. Keyed off the type alone, every
    // package node was grey beside a coloured header (#524).
    const accent = colorForCategory(state.category);
    const base: CSS.Properties = {
        position: "relative",
        backgroundColor: "#ffffff",
        borderRadius: "10px",
        padding: "5px",
        boxShadow: "rgba(0, 0, 0, 0.35) 0px 5px 15px",
    };

    if (state.dashboardOn) {
        // A dashboard tile is a card on a page, so it drops the canvas's accent
        // stripe for the same hairline border, radius and resting shadow every
        // other Curio card carries. The old 2px black square read as a node
        // lifted off the canvas rather than as published content.
        return {
            ...base,
            borderStyle: "solid",
            borderColor: "var(--curio-border)",
            borderWidth: "1px",
            borderRadius: "var(--curio-radius-lg)",
            boxShadow: "var(--curio-shadow-browse-card)",
            padding: "10px",
            resize: "none",
        };
    }

    // A selected node is ringed in its kind's color.
    const ring = state.selected ? `0 0 0 2px ${accent}` : null;

    if (state.notebookCell) {
        // A notebook cell sits on a white page with no outline or shadow, as a
        // Jupyter cell does: only the kind's stripe on the left. The other
        // sides keep a transparent hairline, so `.resizable`'s own border
        // never shows.
        return {
            ...base,
            borderRadius: "8px",
            boxShadow: ring ?? "none",
            borderTopStyle: "solid",
            borderRightStyle: "solid",
            borderBottomStyle: "solid",
            borderLeftStyle: "solid",
            borderTopWidth: "1px",
            borderRightWidth: "1px",
            borderBottomWidth: "1px",
            borderLeftWidth: "4px",
            borderTopColor: "transparent",
            borderRightColor: "transparent",
            borderBottomColor: "transparent",
            borderLeftColor: accent,
        };
    }

    // On the canvas the cell's card stands off the dotted background: a light
    // hairline and a soft shadow, with the kind's stripe on the left. A
    // suggestion keeps its dashed border.
    const suggested = state.suggested === true;
    const sideStyle = suggested ? "dashed" : "solid";
    const sideWidth = suggested ? "2px" : "1px";
    const sideColor = state.acceptable ? "#1d3853" : suggested ? undefined : "var(--curio-border)";
    return {
        ...base,
        borderRadius: "8px",
        boxShadow: ring ? `${ring}, ${NODE_CARD_SHADOW}` : NODE_CARD_SHADOW,
        borderTopStyle: sideStyle,
        borderRightStyle: sideStyle,
        borderBottomStyle: sideStyle,
        borderLeftStyle: "solid",
        borderTopWidth: sideWidth,
        borderRightWidth: sideWidth,
        borderBottomWidth: sideWidth,
        borderLeftWidth: "4px",
        borderTopColor: sideColor,
        borderRightColor: sideColor,
        borderBottomColor: sideColor,
        borderLeftColor: state.acceptable ? "#1d3853" : accent,
    };
};

const buttonAcceptSuggestion: CSS.Properties = {
    position: "absolute",
    top: "-50px",
    cursor: "pointer",
    backgroundColor: "#1E1F23",
    color: "rgb(251, 252, 246)",
    fontFamily: "var(--curio-font-family)",
    padding: "6px 10px",
    fontWeight: "bold",
    border: "none",
    borderRadius: "4px",
};
