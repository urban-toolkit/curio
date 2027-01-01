import React, { useState, useEffect, useMemo, useRef } from "react";

import type { DocumentRun, NodeTemplateId } from "../../registry/types";
// A JavaScript node runs on the JavaScript interpreter, a package's too: on
// the Python one the sandbox raises a SyntaxError on its source.
import { goesByTabs, runsJavaScript, storedResultOnly } from "../../registry/declaredNodes";

// Editor
import type { Monaco } from "@monaco-editor/react";
import Editor from "./Editor";
import { useFlowContext } from "../../providers/FlowProvider";
import { useCollab } from "../../providers/CollaborationProvider";
import { canvasRole } from "../../providers/collab/participants";
import { getCurrentProjectId } from "../../registry/projectPackagesStore";
import { agentsDataflowId } from "../../services/agents/agentEditors";
import { shouldSaveOutputOnRun } from "../../utils/saveOutputDataset";
import { executionResultOutput } from "../../utils/executionResult";
import { rowsAlone, tabsAlone } from "../../utils/flowOutputRef";
import { restoredLine } from "../../utils/restoredOutputs";
import { runKeyOf } from "../../utils/references/runKeys";
import { registerRunNodeAction } from "./runNodeMonacoAction";
import { MissingModuleNotice, type InstallState } from "./MissingModuleNotice";
import { MIN_PROGRESS_MS, readInstallResponse } from "../../utils/libraryInstall";
import { resolveNodeDisplayLabel } from "../../utils/palettePackageFactoryDraft";
import { useProvenanceContext } from "../../providers/ProvenanceProvider";
import { useMonacoExternalValue } from "../../hook/useMonacoExternalValue";
import { useYMonacoBinding } from "./useYMonacoBinding";
import { CredentialHint } from "./CredentialHint";
import { fontToken } from "../../styles/fontTokens";
import {
    credentialLiterals,
    findingsKey,
    firstHostInCode,
    type CredentialFinding,
} from "../../services/connectionKeys/credentialLiterals";
import { usePackageBackendRun } from "../../hook/usePackageBackendRun";
import { useGrammarInputState } from "../../hook/useGrammarInputState";
import { upstreamErroredMessage } from "../../utils/nodeEmptyState";
import { NEEDS_PACKAGE, NOT_RUN } from "../../utils/nodeRunStatus";
import { wiredInputSlots } from "../../utils/inputSlots";
import { ICodeData } from "../../types";
import { ReferenceStrip } from "./widgets/WidgetTag";
import { insertReference, useCodeReferences } from "./widgets/monacoCodeReferences";
import { functionGroups, insertFunctionCall } from "./widgets/functionCalls";
// The module itself, not the services/packages barrel, which a code node needs none of.
import { useNodeFunctions } from "../../services/packages/nodeFunctions";
import { useEditorTooltip } from "./useEditorTooltip";
import type { ChipPreviewSource } from "./widgets/chipPreviewSource";
import type { CodeLanguage, InputScope, ReferenceScope } from "../../utils/references/codeReferences";
import { NOTEBOOK_CODE_EDITOR_MAX, useNotebookEditorHeight } from "./useNotebookEditorHeight";
import { nodeEditorLook } from "./nodeEditorLook";
import { NODE_EDITOR_SCROLLING } from "./nodeEditorScrolling";
import { DOCUMENT_SUGGESTIONS, documentPath, useDocumentRules } from "./documentRules";

/** In a notebook cell the output takes its own height up to this, then scrolls. */
const NOTEBOOK_OUTPUT_MAX = 320;

const NO_REFERENCES: ReferenceScope = { widgets: [], inputs: [] };
const NO_INPUTS: InputScope[] = [];

type CodeEditorProps = {
    setOutputCallback: any;
    data: any;
    output: ICodeData;
    nodeType: NodeTemplateId;
    replacedCode: string; // code with all marks resolved
    sendCodeToWidgets: any;
    replacedCodeDirty: number; // a count of the sends: a change runs the code
    readOnly: boolean;
    defaultValue?: any;
    floatCode?: any;
    /** #662: what the node's references name: its widgets and its inputs. */
    references?: ReferenceScope;
    /** The inputs whose tags sit above the editor, with the widgets'. */
    stripInputs?: InputScope[];
    /** Read an input's columns for its tags. */
    onLoadColumns?: (slot: number) => void;
    widgetLanguage?: CodeLanguage;
    /** How the node's document runs, when it holds one of its package's
     *  grammar and no code: its editor is that grammar's (documentRules). */
    documentRun?: DocumentRun | null;
    /** What its chips' and tags' hovers preview (chipPreviewSource). */
    chipPreviews?: ChipPreviewSource | null;
    /** A run's code put back from the provenance drawer; each new one is
     *  written in, even when it is the code the editor loaded with. */
    restoredCode?: { code: string; nonce: number } | null;
    /** Whether the editor is drawn: not on a dashboard where nobody can see
     *  it. The node runs without it. */
    showsEditor?: boolean;
};

/** dev/117: how long after the last keystroke the code is scanned for a credential literal. */
export const CREDENTIAL_SCAN_DEBOUNCE_MS = 300;
const CREDENTIAL_MARKER_OWNER = "curio-credential";

/** Best-effort Monaco warning markers for the findings; skipped when the
 * Monaco build (or the test fake) has no setModelMarkers. Never an error
 * squiggle: nothing is wrong with the syntax. */
function setCredentialMarkers(monaco: any, editor: any, findings: CredentialFinding[]): void {
    const setMarkers = monaco?.editor?.setModelMarkers;
    const model = editor?.getModel?.();
    if (typeof setMarkers !== "function" || !model) return;
    const severity = monaco?.MarkerSeverity?.Warning ?? 4;
    setMarkers.call(monaco.editor, model, CREDENTIAL_MARKER_OWNER, findings.map((f) => ({
        severity,
        message: "Looks like an API key — use a connection key (curio_secret) instead.",
        startLineNumber: f.line,
        startColumn: 1,
        endLineNumber: f.line,
        endColumn: 1e6,
    })));
}

/** Marks the ResizeObserver this module put on `window`. */
const DEFERS_TO_NEXT_FRAME = Symbol.for("curio.resizeObserverDefersToNextFrame");

/**
 * Once a code editor has mounted, every ResizeObserver runs its callback in the
 * animation frame after the resize, which keeps Monaco's automatic layout from
 * raising "ResizeObserver loop completed with undelivered notifications". The
 * wrapper goes on once: an editor that mounts later finds it there and leaves
 * it, so a callback runs one frame late however many editors the page holds
 * (#742).
 */
function deferResizeObserverCallbacks(): void {
    const Original: any = window.ResizeObserver;
    if (typeof Original !== "function" || Original[DEFERS_TO_NEXT_FRAME]) return;
    const Deferred: any = function (callback: ResizeObserverCallback) {
        return new Original((entries: ResizeObserverEntry[], observer: ResizeObserver) => {
            window.requestAnimationFrame(() => callback(entries, observer));
        });
    };
    Object.assign(Deferred, Original);
    Deferred[DEFERS_TO_NEXT_FRAME] = true;
    window.ResizeObserver = Deferred;
}

function CodeEditor({
    setOutputCallback,
    data,
    output,
    nodeType,
    replacedCode,
    sendCodeToWidgets,
    replacedCodeDirty,
    readOnly,
    defaultValue,
    floatCode,
    references = NO_REFERENCES,
    stripInputs = NO_INPUTS,
    onLoadColumns,
    widgetLanguage = "python",
    documentRun = null,
    chipPreviews = null,
    restoredCode = null,
    showsEditor = true,
}: CodeEditorProps) {
    // The code with all original markers, the node's from the first render: what
    // this floats into the node's code at mount. Floated as the editor's empty
    // "", the node's code read "" until its code came in, and a save then kept
    // "" as the node's code.
    const [code, setCode] = useState<string>(() => (typeof defaultValue === "string" ? defaultValue : ""));
    const [execCount, setExecCount] = useState<number>(0);
    // #662: the mounted editor, for the reference tags and chips.
    const [widgetEditor, setWidgetEditor] = useState<{ editor: any; monaco: any } | null>(null);
    useCodeReferences(widgetEditor?.editor, widgetEditor?.monaco, references, widgetLanguage, {
        hideJsonMarkers: documentRun !== null,
        rules: documentRun?.rules,
    });
    const path = documentRun ? documentPath(data.nodeId) : undefined;
    useDocumentRules(widgetEditor?.monaco, path, documentRun);
    // Its hovers, Monaco's own being off, in the Curio tooltip.
    useEditorTooltip(widgetEditor?.editor, widgetEditor?.monaco, references, widgetLanguage, chipPreviews);
    // In a notebook cell the editor is as tall as its lines and the output
    // takes its own height below it.
    const editorHeight = useNotebookEditorHeight(NOTEBOOK_CODE_EDITOR_MAX);
    const inCell = editorHeight.inCell;

    const {
        workflowNameRef,
        markNodeExecuted,
        markNodeStale,
        markNodeErrored,
        signalNodeExecDone,
        projectId,
        viewerMode,
        defaultSaveOutputDataset,
        isDashboardSource,
        playNodesUpTo,
        nodes,
        edges,
        dashboardOn,
    } = useFlowContext();
    const collab = useCollab();
    const role = canvasRole(viewerMode, collab);
    // Whether a run gives the node's stored result, or the package it needs,
    // and never runs its code.
    const resultOnly = storedResultOnly(nodeType, role);
    // What the node's code can call, for the header's Functions: read as a
    // run of the node would import it, on the dataflow its runs are of. Only
    // where the code is edited: the dashboard page mounts every node of the
    // dataflow, and its tiles' code is read-only, so there it reads nothing.
    const nodeFunctions = useNodeFunctions(
        nodeType && !dashboardOn ? String(nodeType) : null,
        agentsDataflowId(role, projectId, getCurrentProjectId()),
    );
    const headerFunctions = useMemo(
        () => (nodeFunctions.state === "ready" ? functionGroups(nodeFunctions.functions) : []),
        [nodeFunctions],
    );
    // The wired circles: the value on circle k is the code's input_k. A ref,
    // since the run effect below is keyed on the resolved code alone.
    const wiredSlotsRef = useRef<number[]>([]);
    wiredSlotsRef.current = wiredInputSlots(edges ?? [], data.nodeId);
    // The code in a plain gray box over its output, as in a notebook, except
    // on a dashboard tile.
    const look = nodeEditorLook(!!dashboardOn);
    const { nodeExecProv } = useProvenanceContext();
    // dev/91: non-null exactly when this template declares a backendHandler.
    const backendRun = usePackageBackendRun(nodeType);
    // #603: whether a node wired into this one ran and failed, asked the way a
    // chart or a Data Pool asks it.
    const { upstreamErrored, erroredSourceIds } = useGrammarInputState(data.nodeId);
    const failedUpstreamName = (): string | null => {
        const failed = (nodes ?? []).find((n: any) => n?.id === erroredSourceIds[0]);
        if (!failed?.data) return null;
        try {
            return resolveNodeDisplayLabel(failed.data as any);
        } catch {
            return null;
        }
    };

    const replacedCodeDirtyBypass = useRef(false);
    const outputRef = useRef<HTMLDivElement>(null);

    // dev/117: a credential-shaped literal in the code gets a hint — never a
    // block. Typing is scanned after a short pause; content that arrives whole
    // (dataset drop, LLM apply, collab, provenance) is scanned at once. Not a
    // document, which can read no saved key as the hint says to.
    const codeLanguage = runsJavaScript(nodeType) ? "javascript" : "python";
    const [credentialFindings, setCredentialFindings] = useState<CredentialFinding[]>([]);
    const [credentialHost, setCredentialHost] = useState<string | null>(null);
    const [dismissedFindingsKey, setDismissedFindingsKey] = useState<string | null>(null);
    const scanTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const mountedRef = useRef(true);
    const monacoRef = useRef<Monaco | null>(null);
    const editorInstanceRef = useRef<any>(null);
    const scanNow = (value: string) => {
        if (!mountedRef.current || documentRun) return;
        const found = credentialLiterals(value, codeLanguage);
        setCredentialFindings(found);
        setCredentialHost(found.length ? firstHostInCode(value) : null);
    };
    const scheduleScan = (value: string) => {
        if (scanTimerRef.current) clearTimeout(scanTimerRef.current);
        scanTimerRef.current = setTimeout(() => scanNow(value), CREDENTIAL_SCAN_DEBOUNCE_MS);
    };
    useEffect(() => {
        mountedRef.current = true;
        return () => {
            mountedRef.current = false;
            if (scanTimerRef.current) clearTimeout(scanTimerRef.current);
            setCredentialMarkers(monacoRef.current, editorInstanceRef.current, []);
        };
    }, []);
    useEffect(() => {
        setCredentialMarkers(monacoRef.current, editorInstanceRef.current, credentialFindings);
    }, [credentialFindings]);
    const currentFindingsKey = findingsKey(credentialFindings);
    const showCredentialHint =
        credentialFindings.length > 0 && dismissedFindingsKey !== currentFindingsKey;

    // The Monaco model is the source of truth while the user types; `code`
    // only mirrors it. Content flows INTO the editor exclusively through this
    // hook: it applies `defaultValue` when a genuinely new external string
    // arrives (initial load, dataset drop, LLM apply, provenance navigation)
    // and ignores `undefined`/stale flips, so in-progress edits are never
    // clobbered and the cursor never jumps (dev/70). `baselineCodeRef` is the
    // canonical "as-loaded" code: an editor holding something else holds the
    // user's typing.
    const { baselineRef: baselineCodeRef, applyValue, attachEditor } = useMonacoExternalValue({
        externalValue: defaultValue,
        onExternalApply: (value) => {
            setCode(value);
            sendCodeToWidgets(value); // will resolve markers for templated boxes
            scanNow(value); // dev/117: content that arrived whole is scanned at once
        },
    });

    // A run's code put back from the provenance drawer, written into the
    // editor, then handled as content that arrived whole. A default that
    // equals the loaded code never applies, and putting back the first run
    // must.
    useEffect(() => {
        if (!restoredCode) return;
        applyValue(restoredCode.code);
        setCode(restoredCode.code);
        sendCodeToWidgets(restoredCode.code);
        scanNow(restoredCode.code);
    }, [restoredCode]);

    // The node's code in the dataflow's doc, typed together: everyone's
    // keystrokes and cursors, and Ctrl+Z for this tab's typing alone.
    useYMonacoBinding(widgetEditor?.editor, widgetEditor?.monaco, data?.nodeId, {
        canWrite: !readOnly,
        baselineRef: baselineCodeRef,
    });

    // @ts-ignore
    const handleCodeChange = (value, event) => {
        setCode(value);
        // Code written back as its result was made from, by an Undo or a
        // version put back, leaves the node Done.
        const made = output?.code === "success" && runKeyOf(value ?? "", data.widgets, data.selections) === data.executedCode;
        if (!made) markNodeStale(data.nodeId);
        scheduleScan(typeof value === "string" ? value : ""); // dev/117
    };

    // Install state for the missing-library notice (#299). Held here rather
    // than in the notice: pressing Run while pip is still working clears
    // `output.missingModule`, and a child-owned state would unmount with the
    // request still in flight.
    const [installState, setInstallState] = useState<InstallState>({ kind: "idle" });
    // Modules already installed once in this session. A second failure naming
    // one of them is not an install problem, so the notice stops offering the
    // button and says what to do instead.
    const installedOnceRef = useRef<Set<string>>(new Set());

    const installMissingLibrary = async (distribution: string) => {
        setInstallState({ kind: "installing", distribution });
        const startedAt = Date.now();
        try {
            // Imported on the click, not at module load. `packagesApi`
            // re-exports the package registry bootstrap, which pulls in the
            // whole node-adapter graph (vega, autk) - none of which a code
            // node needs to render, and which does not survive jsdom. A
            // static import here made three unrelated test suites carry a
            // mock for a dependency they never use.
            const { packagesApi } = await import("../../services/packages");
            const data = await packagesApi.addLibrary("python", distribution);
            // pip's already-satisfied path returns in microseconds; hold the
            // in-flight state long enough to be seen, without adding any delay
            // to a slow install.
            const elapsed = Date.now() - startedAt;
            if (elapsed < MIN_PROGRESS_MS) {
                await new Promise((r) => window.setTimeout(r, MIN_PROGRESS_MS - elapsed));
            }
            installedOnceRef.current.add(distribution);
            setInstallState({
                kind: "done", distribution, verdict: readInstallResponse(data),
            });
        } catch (e: any) {
            setInstallState({
                kind: "failed", distribution, message: e?.message || String(e),
            });
        }
    };

    // A new run supersedes whatever the last one offered.
    useEffect(() => {
        if (output.code === "exec") setInstallState({ kind: "idle" });
    }, [output.code]);

    // onMount fires once, so the action reads the CURRENT play function through
    // a ref rather than capturing the first render's (#223).
    const runNodeRef = useRef<() => void>(() => {});
    runNodeRef.current = () => playNodesUpTo(data.nodeId);

    const handleEditorMount = (editor: any, monaco: Monaco) => {
        attachEditor(editor);
        monacoRef.current = monaco;
        editorInstanceRef.current = editor;
        setWidgetEditor({ editor, monaco });
        editorHeight.attach(editor, monaco);
        // Ctrl/Cmd+Enter. Registered here rather than on the window because
        // Monaco owns the chord while the editor has focus — and already bound
        // it to "insert line below", which is what the keystroke did before.
        registerRunNodeAction(editor, monaco, () => runNodeRef.current);
    };

    useEffect(() => {
        if (floatCode != undefined) floatCode(code);
    }, [code]);

    useEffect(() => {
        if (output.code === "success" || output.code === "error") {
            setExecCount(prev => prev + 1);
        }
    }, [output.code]);

    // The line that names the file of the node's last result, which stays,
    // grayed, once the node needs a package or a run left it out for one.
    const lastResultRef = useRef("");
    if (output.code === "success" && typeof output.content === "string") {
        const at = output.content.lastIndexOf(restoredLine(""));
        lastResultRef.current = at < 0 ? "" : output.content.slice(at);
    }

    /** A run's reply on the node; a success carries *runKey*, the key the run was sent with. */
    const processExecutionResult = (result: any, runKey: string) => {
        // The same rule a step of a run on the server goes through (useServerRun).
        const { shown, artifact } = executionResultOutput(result, resultOnly);
        if (shown.code === NEEDS_PACKAGE) {
            // Nothing ran and nothing failed: the node tells the runner (UniversalNode).
            setOutputCallback({ ...shown, content: lastResultRef.current });
            return;
        }
        setOutputCallback(shown.code === "success" ? { ...shown, runKey } : shown);
        if (artifact) {
            // outputCallback → applyNewOutput, which centrally auto-installs +
            // surfaces the produced dataset (no manual disk-icon save needed).
            data.outputCallback(data.nodeId, artifact);
            markNodeExecuted(data.nodeId);
        } else {
            // No artifact, so deliberately no outputCallback - nothing is
            // propagated downstream. That left every downstream node unable to
            // tell this apart from "never run", so it advised running the node
            // the user had just watched fail (#347). Record the failure instead,
            // and tell the runner, which then runs nothing below this node (#603).
            markNodeErrored(data.nodeId);
            signalNodeExecDone(data.nodeId, { failed: true });
        }
    };

    /** A run that ended without an output: shown, recorded and reported alike. */
    const failRun = (content: string) => {
        setOutputCallback({ code: "error", content });
        markNodeErrored(data.nodeId);
        signalNodeExecDone(data.nodeId, { failed: true });
    };

    // marks were resolved and new code is available
    useEffect(() => {
        if (!replacedCodeDirtyBypass.current) {
            replacedCodeDirtyBypass.current = true;
            return;
        }
        if (output.code !== "exec") return;
        if (replacedCode === "") {
            failRun("No code to execute");
            return;
        }
        // #603: a node fed by one that failed has nothing to run on. It says
        // which node failed and is not sent to the sandbox, where it could only
        // fail again with a message about missing input.
        if (upstreamErrored) {
            failRun(upstreamErroredMessage(failedUpstreamName()));
            return;
        }
        // What the run is sent with. Its result is stamped with this key, so a
        // selection, widget value or code changed while it runs leaves the
        // node stale.
        const runKey = runKeyOf(code, data.widgets, data.selections);
        // The dataflow the run is of: the one the owner's canvas saves, and on
        // anyone else's the one its link opened. The server knows who runs it:
        // whoever has the link reads and uses the dataflow's results, and an
        // editor the owner invited also reads its datasets and the packages it
        // uses, from the owner's store.
        const runDataflowId = (viewerMode === "shared" ? getCurrentProjectId() : projectId) ?? null;
        if (backendRun) {
            // dev/91: a backendHandler template Runs through the package
            // backend sandbox — registry-driven dispatch, never another
            // hardcoded template-id literal. Its handler reads the rows the
            // input carries, a Data Pool's tabs.
            void backendRun({ content: replacedCode, input: rowsAlone(data.input), dataflowId: runDataflowId }).then((outcome) => {
                if (outcome.ok) {
                    setOutputCallback({ code: "success", content: outcome.content, runKey });
                    markNodeExecuted(data.nodeId);
                } else {
                    failRun(outcome.content);
                }
            });
            return;
        }
        const byTabs = goesByTabs(nodeType);
        const interpreter = (codeLanguage === "javascript" && data.jsInterpreter)
            ? data.jsInterpreter
            : data.pythonInterpreter;
        interpreter.interpretCode(
            code,
            replacedCode,
            byTabs === null ? data.input : tabsAlone(data.input, byTabs),
            data.inputTypes,
            (result: any) => processExecutionResult(result, runKey),
            nodeType,
            data.nodeId,
            workflowNameRef.current,
            nodeExecProv,
            runDataflowId,
            // A node feeding a pinned dashboard tile saves its output whatever
            // its own toggle says: that saved dataset is what lets the tile draw
            // when someone opens the dashboard later.
            shouldSaveOutputOnRun(
                data, defaultSaveOutputDataset, isDashboardSource(data.nodeId),
            ),
            resolveNodeDisplayLabel(data),
            wiredSlotsRef.current,
            // While the run waits, how far what the node reads has downloaded
            // on its first use, as a run on the server says it (useServerRun).
            // The JavaScript interpreter takes a browser's step there, which a
            // node's own code is none of.
            interpreter === data.jsInterpreter
                ? undefined
                : (message: string) => setOutputCallback({ code: "exec", content: message }),
            ...(resultOnly ? [true] : []),
        );
    }, [replacedCodeDirty]);

    // Confine drag-selections that start in the output box to the box itself.
    // We drive the selection manually on every mousemove (anchor at the initial
    // click, focus at the cursor clamped to the box's bounding rect), which
    // overrides the browser's native selection extension so the range never
    // bleeds into other nodes.
    useEffect(() => {
        const el = outputRef.current;
        if (!el) return;

        const caretFromPoint = (x: number, y: number): { node: Node; offset: number } | null => {
            const doc: any = document;
            if (typeof doc.caretRangeFromPoint === "function") {
                const r: Range | null = doc.caretRangeFromPoint(x, y);
                return r ? { node: r.startContainer, offset: r.startOffset } : null;
            }
            if (typeof doc.caretPositionFromPoint === "function") {
                const p = doc.caretPositionFromPoint(x, y);
                return p ? { node: p.offsetNode, offset: p.offset } : null;
            }
            return null;
        };

        const onMouseDown = (e: MouseEvent) => {
            if (e.button !== 0) return;
            if (!(e.target instanceof Node) || !el.contains(e.target)) return;
            // The second press of a double-click (and the third of a triple)
            // is the browser's: it selects the word, or the line, and that
            // cannot leave the box. Driving it here cancelled it.
            if (e.detail > 1) return;

            const anchor = caretFromPoint(e.clientX, e.clientY);
            if (!anchor || !el.contains(anchor.node)) return;

            // Stop the browser from starting its own drag-select; we drive
            // the selection manually so it can't extend outside the box.
            e.preventDefault();

            const sel = window.getSelection();
            sel?.removeAllRanges();
            sel?.setBaseAndExtent(anchor.node, anchor.offset, anchor.node, anchor.offset);

            const onMouseMove = (ev: MouseEvent) => {
                ev.preventDefault();
                const rect = el.getBoundingClientRect();
                const cx = Math.max(rect.left + 1, Math.min(rect.right - 1, ev.clientX));
                const cy = Math.max(rect.top + 1, Math.min(rect.bottom - 1, ev.clientY));
                const focus = caretFromPoint(cx, cy);
                if (!focus || !el.contains(focus.node)) return;
                window.getSelection()?.setBaseAndExtent(anchor.node, anchor.offset, focus.node, focus.offset);
            };

            const onMouseUp = () => {
                document.removeEventListener("mousemove", onMouseMove, true);
                document.removeEventListener("mouseup", onMouseUp, true);
            };

            document.addEventListener("mousemove", onMouseMove, true);
            document.addEventListener("mouseup", onMouseUp, true);
        };

        el.addEventListener("mousedown", onMouseDown);
        return () => {
            el.removeEventListener("mousedown", onMouseDown);
        };
    }, []);

    useEffect(deferResizeObserverCallbacks, []);

    const execLabel = output.code === "exec" ? "[*]:" : execCount > 0 ? `[${execCount}]:` : "[ ]:";
    // A running node says what its run does when the run says so, such as
    // how far its weights have downloaded on their first use. One a run left
    // out shows its last result: its outcome line says why it was not run.
    const said = output.code === NOT_RUN ? lastResultRef.current : output.content;
    const outputText = output.code === "exec"
        ? (typeof output.content === "string" && output.content ? output.content : "Running...")
        : typeof said === "string" && said
            ? said
            : "No output yet";
    const outOfDate = output.code === NEEDS_PACKAGE || output.code === NOT_RUN;

    return (
        <div
            className="nowheel nodrag"
            // Whether the header's Functions are still being read, which a capture waits for.
            data-curio-functions={nodeFunctions.state}
            style={{ height: inCell ? "auto" : "100%", display: "flex", flexDirection: "column", backgroundColor: "#fff", userSelect: "none" }}
        >
            {showCredentialHint ? (
                <CredentialHint
                    findings={credentialFindings}
                    readOnly={readOnly}
                    host={credentialHost}
                    onDismiss={() => setDismissedFindingsKey(currentFindingsKey)}
                />
            ) : null}
            <ReferenceStrip
                nodeId={data?.nodeId}
                widgets={references.widgets}
                inputs={stripInputs}
                selections={references.selections}
                functions={headerFunctions}
                language={widgetLanguage}
                disabled={readOnly}
                onInsert={(inner) => insertReference(widgetEditor?.editor, inner)}
                onInsertFunction={documentRun
                    ? undefined
                    : (fn, module) => insertFunctionCall(widgetEditor?.editor, fn, module)}
                onLoadColumns={onLoadColumns}
                previews={chipPreviews}
            />
            <div className={look.wrapperClassName} style={{ flex: 2, minHeight: 0, ...editorHeight.wrapperStyle }}>
                {/* Uncontrolled on purpose: a per-keystroke `value` round-trip
                    lets a render that lands with a stale string do a full-model
                    replace — dropping characters and throwing the cursor to the
                    end (dev/70). External content arrives via attachEditor /
                    applyValue in useMonacoExternalValue instead. */}
                {showsEditor ? (
                    <Editor
                        height="100%"
                        language={documentRun ? "json" : codeLanguage}
                        theme="vs"
                        path={path}
                        onChange={handleCodeChange}
                        onMount={handleEditorMount}
                        options={{
                            // @ts-ignore
                            inlineSuggest: true,
                            fontSize: 13,
                            fontFamily: fontToken("--curio-font-mono"),
                            formatOnType: true,
                            autoClosingBrackets: "always",
                            minimap: { enabled: false },
                            readOnly: readOnly,
                            scrollBeyondLastLine: false,
                            // As a Jupyter cell scrolls: never wrapped, and each
                            // bar at rest whenever the code runs past its side.
                            ...NODE_EDITOR_SCROLLING,
                            // A plain input box, but on a dashboard tile.
                            ...look.editorOptions,
                            // Monaco draws its hover in the node, where the canvas's
                            // zoom scales it: the Curio tooltip shows it instead
                            // (useEditorTooltip), on a dashboard tile too.
                            hover: { enabled: false },
                            ...(documentRun ? DOCUMENT_SUGGESTIONS : {}),
                        }}
                    />
                ) : null}
            </div>
            <div
                ref={outputRef}
                // `nopan` as well as `nodrag`: in a node that cannot be
                // dragged (a read-only dataflow), react-flow pans the canvas
                // on a press and zooms it on a double-click unless told not to.
                className="nowheel nodrag nopan"
                // The wrapper above carries the same class, so a ".nowheel.nodrag"
                // lookup resolves to it first and picks up Monaco's rendered code
                // lines. Tests read the result through this attribute instead.
                data-curio-node-output="true"
                style={{
                    flex: 1,
                    minHeight: 0,
                    overflowY: "auto",
                    // The output is plain text under the input box, with no
                    // rule above it; a dashboard tile keeps its gray box.
                    backgroundColor: dashboardOn ? "#f7f7f7" : "#ffffff",
                    borderTop: dashboardOn ? "1px solid #e0e0e0" : "none",
                    padding: "4px 8px",
                    // A failed node's error line (NodeOutcomeStrip) sits over
                    // the bottom of the node on the canvas, 8px off its edge
                    // and a text line tall, as does the line of a node a run
                    // left out. This box ends above that line, so
                    // none of the output runs under it or shows in the thin
                    // band between it and the node's edge, and the last line
                    // scrolls clear of it. In a notebook cell the line sits
                    // under the box, and a dashboard tile shows none.
                    ...((output.code === "error" || output.code === NOT_RUN) && !inCell && !dashboardOn
                        ? { marginBottom: "28px" }
                        : {}),
                    // In a notebook cell the output takes its own height. On
                    // the canvas the one of a node that needs a package does
                    // too, up to 60% of the node's body, and the code gives
                    // it up: how to get the package comes last in its words.
                    ...(inCell ? { flex: "none", maxHeight: `${NOTEBOOK_OUTPUT_MAX}px`, padding: "6px 8px 0" } : {}),
                    ...(output.code === NEEDS_PACKAGE && !inCell && !dashboardOn
                        ? { flex: "0 1 auto", maxHeight: "60%" }
                        : {}),
                    fontSize: "11px",
                    fontFamily: "var(--curio-font-mono)",
                    whiteSpace: "pre-wrap",
                    color: output.code === "error" ? "#c0392b" : outOfDate ? "#8b8b93" : "#333",
                    userSelect: "text",
                    cursor: "text",
                }}
            >
                <span style={{ color: "#303F9F", fontWeight: "bold", marginRight: "6px" }}>{execLabel}</span>
                {outputText}
                {output.missingModule ? (
                    <MissingModuleNotice
                        notice={output.missingModule}
                        state={installState}
                        retried={
                            !!output.missingModule.distribution
                            && installedOnceRef.current.has(output.missingModule.distribution)
                            && installState.kind === "idle"
                        }
                        onInstall={(d) => void installMissingLibrary(d)}
                        onRunNode={() => runNodeRef.current()}
                    />
                ) : null}
            </div>
        </div>
    );
}

export default CodeEditor;
