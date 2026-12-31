// A dashboard viewer's runs (#1117). A change to a control a pinned tile shows
// reruns the dataflow on the server once the changes settle (useAutoRun, with
// FlowProvider's start), which never changes the dataflow; on open, a tile with no saved
// output runs the nodes before it with the saved values. There is no Run,
// Reset or auto-run button.
//
// The server plans the run (runs/viewer.py) and keeps each step's output for
// the next viewer who picks the same values. Each step reaches its node as a
// canvas run's does (useStepOutcomes), restored as a load restores an output,
// and its artifacts are read through the dashboard's own routes
// (dashboardRunFiles). A node a later change no longer reaches gets its saved
// output back, and so does every node when the values are the saved ones. A run
// brings the result of every step that differs from the saved dataflow, those
// this change left as they were too: only a new one is handed on, so a chart
// or a map none of whose inputs changed stays as it is.
//
// A step only a browser runs (an Autark compute node, or an Autark map or plot
// that also loads data or runs a pass) is the page's. The run ends asking for
// it (`needs_canvas`); the page runs the node as a canvas's run on the server
// walks its browser part (useRunAll.playNodes), sends what it made to the run
// (dashboardRunSteps), and starts the run again with the same values and
// token, which runs the steps below on that. A node that cannot run here, as
// without WebGPU, shows why, and the nodes and tiles below say which step
// could not run (`stopped`).
//
// A map can be told that a raster is gone: a Python node's, which an Autark
// node handed on by its name, so the map reads the Autark node's saved output
// and the raster is no longer there. It draws its other layers. Once every
// tile has drawn, the page asks one time for the raster to be made again, by a
// start that names the output (`again`), of which the server runs what it
// finds gone (projects/handed_on_rasters.py). It asks only when each tile that
// reads the output was told so: a chart beside the map keeps its saved rows.
// A start so asked for that is refused, or a run that fails, says nothing, and
// the tiles stay as they were. Every later start names the output too, or a
// change of another control would put the saved one back, unless a run could
// not make it again.
//
// A start the server refuses because another tab of the browser signed in or
// out since the page opened loads the page again, its tiles computing until it
// does (standalone/signInElsewhere.ts).
import React, { useEffect, useRef, useState } from "react";
import type { ReactFlowInstance } from "reactflow";
import type { useToastContext } from "../ToastProvider";
import { dashboardRunsApi, type DashboardRunEvent } from "../../services/runs/dashboardRunsApi";
import { forgetDashboardRunFiles, rememberDashboardRunFiles } from "../../services/runs/dashboardRunFiles";
import { forgetDashboardMedia } from "../../services/runs/dashboardMedia";
import {
    askPage, forgetPageSteps, keepPageResult, pageResultNotKept, whyNotKept,
} from "../../services/runs/dashboardRunSteps";
import { loadsAgainFor, startTaken } from "../../standalone/signInElsewhere";
import { dashboardSourceNodeIds, tileSourceNodeIds } from "../../utils/dashboardLayout";
import { sandboxArtifactId } from "../../utils/flowOutputRef";
import { resolveNodeDisplayLabel } from "../../utils/palettePackageFactoryDraft";
import { dashboardValues, type DashboardValues } from "../../utils/widgets/dashboardControls";
import type { IOutput } from "./flowTypes";
import { directedEdgesOf } from "./runLevels";
import { STOPPED_MESSAGE, nodeChangeFor, showRunning, type NodeChange } from "./serverRunSteps";
import type { StepOutcomes } from "./useStepOutcomes";

/** What starts a run: a control a visitor changed, the page's opening, or a raster its tiles were told is gone. */
type StartedBy = "change" | "opening" | "raster";

/** What a run was started with, which the start after the page's part repeats. */
interface StartedWith {
    by: StartedBy;
    /** The values the run was started with: the page's part runs on them too. */
    values: DashboardValues;
    /** The saved outputs asked for again, by name. */
    again: string[];
    /** What the page made of the steps earlier runs of these values left to it. */
    pageOutputs: Record<string, string>;
}

interface FollowedDashboardRun extends StartedWith {
    runId: string;
    token: string;
    controller: AbortController;
    /** Nodes whose finished step reached them, so a replayed event is not applied twice. */
    applied: Set<string>;
    /** Nodes this run showed as running. */
    started: Set<string>;
    /** The steps only a browser runs, which this run left to the page. */
    browserSteps: string[];
    /** The steps below them, which wait for what the page makes. */
    waiting: string[];
    /** The steps that failed on the server: the run ends there. */
    failed: string[];
    /** The run ended asking for the page's part, which carries it on. */
    handedToPage: boolean;
    done: boolean;
}

interface Saved {
    /** The outputs the page opened with, by node. */
    outputs: Map<string, IOutput>;
}

/** useRunAll's playNodes: run nodes as Run All would, each reported when done. */
type PlayNodes = (
    nodeIds: string[],
    hooks?: {
        onNodeDone?: (nodeId: string, outcome: { failed: boolean; skipReason?: string; message?: string }) => void;
        onFinish?: () => void;
    },
) => boolean;

export function useDashboardRun({ enabled, reactFlow, outcomes, outputsRef, showToast, playNodes }: {
    enabled: boolean;
    reactFlow: ReactFlowInstance;
    outcomes: StepOutcomes;
    outputsRef: React.MutableRefObject<IOutput[]>;
    showToast: ReturnType<typeof useToastContext>["showToast"];
    playNodes: PlayNodes;
}) {
    // From the change's start until the run's end: the tiles below wait to
    // draw (UniversalNode reads it as serverRunActive) and say they are
    // computing (useGrammarInputState), and a change made meanwhile runs once
    // it ends (useAutoRun).
    const [active, setActive] = useState(false);
    // Why the last run stopped before the tiles: at a step this browser could
    // not run, or a run refused, lost or left unfinished. It is what a tile
    // left with nothing says (useGrammarInputState), where "Computing..."
    // would wait for nothing. The next start clears it.
    const [stopped, setStopped] = useState<string | null>(null);
    // How far each step's downloads on first use have come, by node, as its
    // progress says (owner, 11-17, "2b"): the node that downloads is often
    // hidden, so the tiles below it say it under "Computing..."
    // (useGrammarInputState). A step's empty message, its outcome and the
    // run's end take it away.
    const [downloads, setDownloads] = useState<Record<string, string>>({});
    const sayDownload = (nodeId: string, message: string) => {
        setDownloads((prev) => {
            if (message) return prev[nodeId] === message ? prev : { ...prev, [nodeId]: message };
            if (!(nodeId in prev)) return prev;
            const rest = { ...prev };
            delete rest[nodeId];
            return rest;
        });
    };
    const projectIdRef = useRef<string | null>(null);
    // Between a start and its answer.
    const startingRef = useRef(false);
    const followedRef = useRef<FollowedDashboardRun | null>(null);
    const savedRef = useRef<Saved | null>(null);
    // The nodes that show what a viewer's run made of them, on the server or on
    // this page: an output, or why there is none.
    const changedRef = useRef(new Set<string>());
    // Those of them that show no output: it failed, was left out, or never ended.
    const withoutRef = useRef(new Set<string>());
    // What each tile that draws told last (`drawn`).
    const drawnRef = useRef(new Map<string, string[] | null>());
    // The saved outputs the page asked for again, their raster gone, each with
    // its node, or with none once the next starts no longer name it.
    const askedRef = useRef(new Map<string, string | null>());
    const askTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

    /**
     * Show a result on its node, passed downstream as a load restores an
     * output, the dataflow unchanged. Not passed on when the nodes below hold
     * that very output, unless it was made *again* under its name.
     */
    const show = (nodeId: string, change: Extract<NodeChange, { kind: "result" }>, again = false) => {
        const name = sandboxArtifactId(change.reply?.output);
        const held = outputsRef.current.find((output) => output.nodeId === nodeId);
        const heldBelow = !again && !!name && !withoutRef.current.has(nodeId) && sandboxArtifactId(held?.output) === name;
        if (name) withoutRef.current.delete(nodeId);
        else withoutRef.current.add(nodeId);
        outcomes.showResult(nodeId, change, heldBelow ? { live: false, handsOn: false } : { live: false });
    };

    /** Put each node's saved output back, as the page opened with it. */
    const restoreSaved = (nodeIds: Iterable<string>) => {
        for (const nodeId of nodeIds) {
            const saved = savedRef.current?.outputs.get(nodeId);
            changedRef.current.delete(nodeId);
            if (!saved) continue;
            show(nodeId, { kind: "result", reply: { stdout: [], stderr: "", output: saved.output } });
        }
    };

    /**
     * Say why a run came to nothing: on the tiles left with nothing, and in a
     * toast. One that was to make a raster again leaves the page as it was.
     */
    const sayStopped = (by: StartedBy, why: string, kind: "error" | "warning") => {
        if (by === "raster") return;
        setStopped(why);
        showToast(why, kind);
    };

    const apply = (run: FollowedDashboardRun, nodeId: string, change: NodeChange | null) => {
        if (!change) return;
        // Of a run that makes a raster again, a node takes what it made, and
        // keeps what it shows when it made nothing.
        if (run.by === "raster" && !(change.kind === "result" && change.reply?.output?.path)) return;
        changedRef.current.add(nodeId);
        // A running node says what its run does, such as how far what it
        // reads has downloaded, as on the canvas (useServerRun).
        if (showRunning(change, nodeId, run, outcomes.showOnNode)) return;
        if (run.applied.has(nodeId)) return;
        run.applied.add(nodeId);
        if (change.kind === "result") {
            show(nodeId, change, run.by === "raster");
            return;
        }
        withoutRef.current.add(nodeId);
        if (change.kind === "skipped") outcomes.showSkipped(nodeId, change.reason);
        else outcomes.showOnNode(nodeId, { code: "error", content: STOPPED_MESSAGE });
    };

    const end = (run: FollowedDashboardRun) => {
        if (run.done) return;
        run.done = true;
        run.controller.abort();
        if (followedRef.current === run) followedRef.current = null;
        // A node still running as its run ended shows no result.
        for (const nodeId of run.started) if (!run.applied.has(nodeId)) withoutRef.current.add(nodeId);
        // An output its node still shows is one the run could not make again. A
        // map hands on what it read, so it can name the old one until it draws.
        for (const { nodeId, output } of outputsRef.current) {
            const name = sandboxArtifactId(output);
            if (name && run.again.includes(name) && askedRef.current.get(name) === nodeId) askedRef.current.set(name, null);
        }
        setActive(false);
        setDownloads({});
    };

    /**
     * What the page made of *nodeId*, which it just ran for a run: the output
     * the node sent the run itself (an Autark node does), or its output held
     * on the page, sent to the run now (rows a node made on the page).
     */
    const pageResultOf = async (nodeId: string): Promise<string | null> => {
        const output: any = outputsRef.current.find((o) => o.nodeId === nodeId)?.output;
        if (!output || typeof output !== "object") return null;
        if (typeof output.path === "string" && output.path) return output.path;
        if (output.data == null) return null;
        return (await keepPageResult(nodeId, output)).path;
    };

    /** A step as its header names it, and as Run All names a failed node (useRunAll). */
    const stepName = (nodeId: string) => {
        const data = reactFlow.getNode(nodeId)?.data;
        return (data && resolveNodeDisplayLabel(data)) || nodeId;
    };

    /**
     * The nodes below a step the page could not run say so, as a run says it
     * of a failed node. A step that ran but whose result the run could not
     * keep (a busy server) is not the browser's doing, and says that instead,
     * in the words of the run's answer when it said why (a store out of room).
     */
    const showWaitingSkipped = (run: FollowedDashboardRun, failed: string[]) => {
        if (run.by === "raster") return;
        const said = whyNotKept(failed[0]);
        const why = said
            ? `"${stepName(failed[0])}" ran, but its result could not be kept: ${said}`
            : pageResultNotKept(failed[0])
                ? `"${stepName(failed[0])}" ran, but its result could not be kept. Change a control to run it again.`
                : `"${stepName(failed[0])}" could not run in this browser.`;
        for (const nodeId of run.waiting) outcomes.showSkipped(nodeId, `No data yet: ${why}`);
        for (const nodeId of [...failed, ...run.waiting]) {
            changedRef.current.add(nodeId);
            withoutRef.current.add(nodeId);
        }
        setStopped(why);
    };

    /**
     * A run that ended short of the tiles: a step failed on the server, or the
     * run was stopped. What a tile left with nothing says, naming the step and
     * no node to open, where "Computing..." would wait for nothing. A tile
     * that shows an output keeps it, so after a change the page says it too:
     * on opening no control has changed, and no tile shows the results of
     * other values.
     */
    const showEndedShort = (run: FollowedDashboardRun, status: string) => {
        if (run.by === "raster") return;
        if (run.failed.length > 0) {
            const failed = `"${stepName(run.failed[0])}" failed.`;
            setStopped(failed);
            if (run.by === "change") showToast(`${failed} The views that use it keep the results they had.`, "error");
        } else if (status === "cancelled" || status === "interrupted") {
            const interrupted = "This dashboard's run was interrupted. Change a control to run it again.";
            setStopped(interrupted);
            if (run.by === "change") showToast(interrupted, "warning");
        }
    };

    /**
     * Run the steps *run* left to the page, send what they made, and start
     * the run again on that, with the same values and token.
     */
    const finishInPage = async (run: FollowedDashboardRun) => {
        const projectId = projectIdRef.current;
        if (!projectId) {
            end(run);
            return;
        }
        askPage(projectId, run.runId, run.token, run.browserSteps, run.by === "raster");
        try {
            // The results before these steps reach them a tick after they land,
            // as a load's do (useApplyOutput's hydrateRestoredOutputs), and a
            // run's whole stream can land at once: the steps run once their
            // inputs are in, not on the inputs they held before.
            await new Promise<void>((resolve) => setTimeout(resolve, 0));
            if (followedRef.current !== run) return;
            const made = new Map<string, Promise<string | null>>();
            const failed: string[] = [];
            await new Promise<void>((resolve) => {
                const playing = playNodes([...run.browserSteps], {
                    onNodeDone: (nodeId, outcome) => {
                        if (outcome.failed) {
                            failed.push(nodeId);
                            return;
                        }
                        changedRef.current.add(nodeId);
                        made.set(nodeId, pageResultOf(nodeId));
                    },
                    onFinish: () => resolve(),
                });
                if (!playing) resolve();
            });
            const pageOutputs = { ...run.pageOutputs };
            for (const [nodeId, result] of made) {
                const path = await result.catch(() => null);
                if (path) pageOutputs[nodeId] = path;
                else failed.push(nodeId);
            }
            if (followedRef.current !== run) return;
            if (failed.length > 0 || run.browserSteps.some((nodeId) => !pageOutputs[nodeId])) {
                showWaitingSkipped(run, failed.length > 0 ? failed : run.browserSteps);
                end(run);
                return;
            }
            const { by, values, again } = run;
            const next = await dashboardRunsApi.start(projectId, values, {
                token: run.token, browserOutputs: pageOutputs, ...(again.length > 0 ? { again } : {}),
            });
            if (followedRef.current !== run) return;
            if (!next.runId || !next.token) {
                end(run);
                return;
            }
            // The run carries on as the next one: the tiles keep waiting.
            run.done = true;
            run.controller.abort();
            follow(projectId, next.runId, next.token, { by, values, again, pageOutputs });
        } catch (err: any) {
            if (loadsAgainFor(err, projectId)) return;
            sayStopped(run.by, err?.message || "This dashboard could not finish its run.", "error");
            end(run);
        } finally {
            forgetPageSteps();
        }
    };

    const onEvent = (run: FollowedDashboardRun, event: DashboardRunEvent) => {
        if (followedRef.current !== run) return;
        if (event.kind === "run_finished") {
            // The steps left to the page are its to play, whether nodes below
            // them wait (`needs_canvas`) or only a tile reads them (`succeeded`).
            const leftToPage = event.status === "needs_canvas" || event.status === "succeeded";
            if (leftToPage && run.browserSteps.length > 0) {
                run.handedToPage = true;
                void finishInPage(run);
            } else {
                showEndedShort(run, event.status);
                end(run);
            }
            return;
        }
        if (event.kind === "step_progress") {
            // The step still runs: only what its node says changes, and what
            // the tiles below it say, until its outcome lands.
            if (!run.applied.has(event.nodeId)) sayDownload(event.nodeId, event.message ?? "");
            apply(run, event.nodeId, nodeChangeFor(event, undefined, { started: true }));
            return;
        }
        if (event.kind === "step_finished") sayDownload(event.nodeId, "");
        if (event.kind === "step_finished" && event.status === "error") run.failed.push(event.nodeId);
        if (event.kind !== "step_started" && event.kind !== "step_finished") return;
        if (event.kind === "step_finished" && event.status === "browser") {
            run.browserSteps.push(event.nodeId);
            return;
        }
        if (event.kind === "step_finished" && event.status === "waiting") {
            run.waiting.push(event.nodeId);
            return;
        }
        const projectId = projectIdRef.current;
        if (event.kind === "step_finished" && projectId) {
            // Read on the dashboard's own routes, before the node asks for them.
            rememberDashboardRunFiles(projectId, run.token, [event.output?.path, ...(event.artifactIds ?? [])]);
        }
        apply(run, event.nodeId, nodeChangeFor(event, undefined, { started: run.started.has(event.nodeId) }));
    };

    const follow = (projectId: string, runId: string, token: string, startedWith: StartedWith) => {
        const run: FollowedDashboardRun = {
            ...startedWith, runId, token, controller: new AbortController(), applied: new Set(), started: new Set(),
            browserSteps: [], waiting: [], failed: [], handedToPage: false, done: false,
        };
        followedRef.current = run;
        dashboardRunsApi
            .follow(projectId, runId, token, (event) => onEvent(run, event), run.controller.signal)
            .then(() => { if (!run.handedToPage) end(run); }, () => {
                if (run.handedToPage) return;
                if (!run.done) {
                    sayStopped(run.by, "Lost track of this dashboard's run. Change a control to run it again.", "warning");
                }
                end(run);
            });
    };

    /**
     * Run the dashboard with its controls' values as they stand, or join the
     * run of those values already going. Nothing to run (the values are the
     * saved ones): every node shows its saved output again.
     */
    const start = async (by: StartedBy = "change") => {
        const projectId = projectIdRef.current;
        if (!enabled || !projectId || followedRef.current || startingRef.current) return;
        startingRef.current = true;
        setActive(true);
        if (by !== "raster") setStopped(null);
        setDownloads({});
        const values = dashboardValues(reactFlow.getNodes());
        const again = [...askedRef.current].filter(([, nodeId]) => nodeId).map(([name]) => name);
        let started;
        try {
            started = await (again.length > 0
                ? dashboardRunsApi.start(projectId, values, { again })
                : dashboardRunsApi.start(projectId, values));
        } catch (err: any) {
            if (loadsAgainFor(err, projectId)) return;
            setActive(false);
            sayStopped(by, err?.message || "This dashboard could not run.", err?.status === 429 ? "warning" : "error");
            return;
        } finally {
            startingRef.current = false;
        }
        startTaken(projectId);
        // A node this change does not reach shows its saved output again.
        const planned = new Set(started.nodeIds ?? []);
        restoreSaved([...changedRef.current].filter((nodeId) => !planned.has(nodeId)));
        if (!started.runId || !started.token) {
            setActive(false);
            return;
        }
        follow(projectId, started.runId, started.token, { by, values, again, pageOutputs: {} });
    };

    /**
     * Ask, one time for each, for the saved outputs whose raster is gone, as
     * every tile that reads one was told. Not while a run goes, and not before
     * each tile whose sources hold an output has drawn: a run holds back the
     * drawings that have yet to begin.
     */
    const askForRasters = () => {
        if (followedRef.current || startingRef.current) return;
        const nodes = reactFlow.getNodes();
        const edges = directedEdgesOf(reactFlow.getEdges());
        const tiles = nodes.filter((node) => node.data?.dashboardPinned).map((node) => ({
            reads: [...tileSourceNodeIds([node.id], nodes, edges)],
            told: drawnRef.current.get(node.id),
        }));
        const holdsOutput = (nodeId: string) => outputsRef.current.some((output) => output.nodeId === nodeId);
        if (tiles.some(({ reads, told }) => told === null && reads.every(holdsOutput))) return;
        const gone = [...(savedRef.current?.outputs ?? [])].flatMap(([nodeId, { output }]) => {
            const name = sandboxArtifactId(output);
            const readers = tiles.filter(({ reads }) => reads.includes(nodeId));
            const allTold = readers.length > 0 && readers.every(({ told }) => !!name && told?.includes(name));
            return name && allTold && !askedRef.current.has(name) ? [{ name, nodeId }] : [];
        });
        if (gone.length === 0) return;
        gone.forEach(({ name, nodeId }) => askedRef.current.set(name, nodeId));
        void start("raster");
    };

    // Asked for in a moment of its own: a tile about to draw again has said so
    // by then, and a change that waited for a run to end has started its own.
    const askSoon = () => {
        clearTimeout(askTimerRef.current);
        askTimerRef.current = setTimeout(askForRasters, 0);
    };

    /**
     * The tile *nodeId* drew, or said why it cannot, and was told that the
     * outputs *gone* name a raster the dataflow no longer has; null while it
     * has yet to (UniversalNode).
     */
    const drawn = (nodeId: string, gone: string[] | null) => {
        drawnRef.current.set(nodeId, gone);
        if (gone) askSoon();
    };

    // What the tiles were told while a run went is asked for once it ended.
    useEffect(() => {
        if (enabled && !active) askSoon();
    }, [active]);

    /**
     * The dashboard of *projectId* opened: what its nodes are saved with is
     * kept, and a tile with no saved output runs the nodes before it.
     */
    const opened = (projectId: string) => {
        if (!enabled) return;
        projectIdRef.current = projectId;
        const nodes = reactFlow.getNodes();
        savedRef.current = {
            outputs: new Map(outputsRef.current.map((output) => [output.nodeId, output])),
        };
        const sources = dashboardSourceNodeIds(nodes, reactFlow.getEdges());
        if ([...sources].some((nodeId) => !savedRef.current?.outputs.has(nodeId))) void start("opening");
    };

    // Leaving the page stops following; what the runs made is not read again,
    // nor are the files the dashboard's outputs name.
    useEffect(() => () => {
        const run = followedRef.current;
        if (run) { run.done = true; run.controller.abort(); }
        clearTimeout(askTimerRef.current);
        forgetDashboardRunFiles();
        forgetDashboardMedia();
        forgetPageSteps();
    }, []);

    return { active, stopped, downloads, start, opened, drawn };
}
