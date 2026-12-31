/**
 * A dashboard viewer's runs (#1117), as the page drives them
 * (providers/flow/useDashboardRun.ts):
 *
 * - the values sent are every control the pinned tiles show, but a read-only kind;
 * - on open, a tile with no saved output runs the nodes before it, and a page
 *   whose tiles all have theirs asks nothing, one that lacks what only a code
 *   node's controls are fed among them;
 * - each step reaches its node as a canvas run's does (useStepOutcomes),
 *   restored as a load restores an output, and its artifacts are read on the
 *   dashboard's own routes with the run's token;
 * - while a step runs, its node says what its run says it does, such as how
 *   far its weights have downloaded, as on the canvas;
 * - a node a later run does not reach, and every node when nothing needs to
 *   run, shows its saved output again: one the server or the page ran, and one
 *   a run left with no result;
 * - a result the nodes below hold already goes no further than its own node, so
 *   no chart and no map draws again for it, unless that node showed no result
 *   since;
 * - a step only a browser runs is the page's: it runs the node, sends what it
 *   made, and starts the run again on that with the same values and token,
 *   also when only a tile reads it and the run ends succeeded; a node it
 *   cannot run leaves the nodes below saying so, and so does one whose result
 *   the server could not keep, in the words of the server's answer when it
 *   said why, else in words of its own;
 * - several such steps, as two scenarios of two GPU steps leave four, are
 *   played together, each one's result is sent, and the run starts again once,
 *   after the last; one the page cannot run leaves the nodes below naming it;
 * - a saved output whose raster is gone, as every tile that reads it was told,
 *   is asked for again once every tile has drawn, one time; every later start
 *   names it too, and a run that comes to nothing leaves the page as it was.
 */
import { act, renderHook, waitFor } from "@testing-library/react";

import { NodeType } from "../../constants";
import { dashboardRunRead, forgetDashboardRunFiles } from "../../services/runs/dashboardRunFiles";
import { askedOfPage, askedQuietly, keepPageResult } from "../../services/runs/dashboardRunSteps";
import { useDashboardRun } from "../../providers/flow/useDashboardRun";
import { dashboardValues } from "../../utils/widgets/dashboardControls";

const mockStart = jest.fn();
const mockFollow = jest.fn();
const mockKeepStep = jest.fn();

jest.mock("../../services/runs/dashboardRunsApi", () => ({
    ...jest.requireActual("../../services/runs/dashboardRunsApi"),
    dashboardRunsApi: {
        start: (...args: unknown[]) => mockStart(...args),
        follow: (...args: unknown[]) => mockFollow(...args),
        keepStep: (...args: unknown[]) => mockKeepStep(...args),
    },
}));

const period = {
    name: "period", type: "choice", label: "Period", default: "Date",
    options: { choices: ["Date", "Month", "Year"], display: "radio" },
};
const note = { name: "note", type: "text", default: "" };
const day = { name: "day", type: "date", label: "Day", default: "2027-12-21" };
const dayTile = () => ({ id: "day", data: { nodeId: "day", dashboardPinned: true, widgets: [{ ...day }] } });

function makeNodes(): any[] {
    return [
        { id: "param", data: { nodeId: "param", dashboardPinned: true, code: "return [!! period !!]", widgets: [{ ...period }] } },
        { id: "notes", data: { nodeId: "notes", dashboardPinned: true, widgets: [{ ...note }] } },
        { id: "grid", data: { nodeId: "grid", code: "return input_0", widgets: [] } },
        { id: "chart", data: { nodeId: "chart", dashboardPinned: true } },
    ];
}
const EDGES = [{ id: "grid-chart", source: "grid", target: "chart" }];
const SAVED_GRID = { nodeId: "grid", output: { path: "saved-grid", dataType: "str" } };

function setUp(
    { saved = [SAVED_GRID], playNodes = jest.fn(() => true), extra = [], edges = EDGES }: {
        saved?: any[]; playNodes?: jest.Mock; extra?: any[]; edges?: any[];
    } = {},
) {
    const nodes = [...makeNodes(), ...extra];
    const outputsRef: { current: any[] } = { current: [...saved] };
    // As useStepOutcomes does, the page then holds what a result handed on.
    const showResult = jest.fn((nodeId: string, change: any, { handsOn = true }: { live: boolean; handsOn?: boolean }) => {
        const output = change.reply?.output;
        if (!handsOn || !output?.path) return;
        const at = outputsRef.current.findIndex((held) => held.nodeId === nodeId);
        if (at < 0) outputsRef.current.push({ nodeId, output });
        else outputsRef.current[at] = { nodeId, output };
    });
    const outcomes = { showOnNode: jest.fn(), showResult, showSkipped: jest.fn() };
    const showToast = jest.fn();
    const reactFlow: any = {
        getNodes: () => nodes,
        getEdges: () => edges,
        getNode: (id: string) => nodes.find((node) => node.id === id),
    };
    const hook = renderHook(() => useDashboardRun({
        enabled: true, reactFlow, outcomes, outputsRef, showToast, playNodes,
    }));
    return { nodes, outcomes, showToast, hook, outputsRef, playNodes };
}

/** The stream of the run the last start answered, held open until the test ends it. */
function followed() {
    const calls = mockFollow.mock.calls;
    const [projectId, runId, token, onEvent] = calls[calls.length - 1] as [string, string, string, (e: any) => void];
    return { projectId, runId, token, emit: (event: any) => act(() => { onEvent(event); }) };
}

beforeEach(() => {
    mockStart.mockReset();
    mockFollow.mockReset().mockImplementation(() => new Promise(() => {}));
    mockKeepStep.mockReset();
    forgetDashboardRunFiles();
});

describe("the values a viewer's run takes", () => {
    test("are every control the pinned tiles show, but a read-only kind and an unpinned node's", () => {
        const nodes = makeNodes();
        nodes[2].data.widgets = [{ ...period, name: "unpinned" }] as any;
        expect(dashboardValues(nodes)).toEqual({ param: { period: "Date" } });
        nodes[0].data.widgets[0] = { ...period, value: "Month" } as any;
        expect(dashboardValues(nodes)).toEqual({ param: { period: "Month" } });
    });

    test("hold a pinned date as its text, the saved one until a viewer picks another", () => {
        const nodes = [...makeNodes(), dayTile()];
        expect(dashboardValues(nodes)).toEqual({ param: { period: "Date" }, day: { day: "2027-12-21" } });
        nodes[4].data.widgets = [{ ...day, value: "2027-06-21" }];
        expect(dashboardValues(nodes)).toEqual({ param: { period: "Date" }, day: { day: "2027-06-21" } });
    });
});

describe("on open", () => {
    test("a page whose tiles all have their saved output asks nothing", async () => {
        const { hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        expect(mockStart).not.toHaveBeenCalled();
    });

    test("a tile with no saved output runs the nodes before it, with the saved values", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook } = setUp({ saved: [] });
        await act(async () => { hook.result.current.opened("dash-1"); });
        expect(mockStart).toHaveBeenCalledWith("dash-1", { param: { period: "Date" } });
        expect(followed()).toMatchObject({ projectId: "dash-1", runId: "r1", token: "t1" });
        expect(hook.result.current.active).toBe(true);
    });

    test("a page without what only a code node's controls are fed asks nothing", async () => {
        const python = (id: string, data: object) => ({ id, type: NodeType.PYTHON_COMPUTATION, data: { nodeId: id, ...data } });
        const { hook } = setUp({
            extra: [python("city", {}), python("pick", { dashboardPinned: true, widgets: [{ ...day }] })],
            edges: [...EDGES, { id: "city-pick", source: "city", target: "pick", targetHandle: "in" }],
        });
        await act(async () => { hook.result.current.opened("dash-1"); });
        expect(mockStart).not.toHaveBeenCalled();
    });
});

describe("a change", () => {
    test("reruns the dashboard, and each step reaches its node as a canvas run's does", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { nodes, outcomes, hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        nodes[0].data.widgets = [{ ...period, value: "Month" }] as any;

        await act(async () => { await hook.result.current.start(); });
        expect(mockStart).toHaveBeenCalledWith("dash-1", { param: { period: "Month" } });
        const run = followed();
        run.emit({ kind: "step_started", nodeId: "grid", startedAt: 1 });
        expect(outcomes.showOnNode).toHaveBeenCalledWith("grid", { code: "exec", content: "" });
        run.emit({
            kind: "step_finished", nodeId: "grid", status: "ok",
            output: { path: "art-1", dataType: "outputs" }, artifactIds: ["art-1", "art-1-part"],
        });

        // Restored as a load restores an output: passed on, the dataflow unchanged.
        expect(outcomes.showResult).toHaveBeenCalledWith(
            "grid",
            expect.objectContaining({ kind: "result", reply: expect.objectContaining({ output: { path: "art-1", dataType: "outputs" } }) }),
            { live: false },
        );
        // Every artifact the output holds is read on the dashboard's route, with the token.
        const read = dashboardRunRead("art-1-part", "get", new URLSearchParams({ fileName: "art-1-part" }));
        expect(read?.url).toContain("/api/projects/dash-1/dashboard/outputs/get?fileName=art-1-part");
        expect(read?.headers).toEqual({ "X-Curio-Run-Token": "t1" });
        expect(dashboardRunRead("someone-elses", "get", new URLSearchParams())).toBeUndefined();

        run.emit({ kind: "run_finished", status: "succeeded", ok: 1, failed: 0, skipped: 0, waiting: 0 });
        expect(hook.result.current.active).toBe(false);
    });

    test("a step's progress shows on its node while it runs, as on the canvas: its weights downloading, then Running... again", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { outcomes, hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });
        const run = followed();
        const message = "Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)";

        run.emit({ kind: "step_started", nodeId: "grid", startedAt: 1 });
        run.emit({ kind: "step_progress", nodeId: "grid", message, done: 1210000000, total: 3440000000 });
        expect(outcomes.showOnNode).toHaveBeenLastCalledWith("grid", { code: "exec", content: message });

        // The downloads over, the node runs.
        run.emit({ kind: "step_progress", nodeId: "grid", message: "" });
        expect(outcomes.showOnNode).toHaveBeenLastCalledWith("grid", { code: "exec", content: "" });

        run.emit({ kind: "step_finished", nodeId: "grid", status: "ok", output: { path: "art-1", dataType: "str" } });
        expect(outcomes.showResult).toHaveBeenCalledTimes(1);
        // A progress replayed after the outcome changes nothing.
        outcomes.showOnNode.mockClear();
        run.emit({ kind: "step_progress", nodeId: "grid", message });
        expect(outcomes.showOnNode).not.toHaveBeenCalled();
        expect(hook.result.current.active).toBe(true);
    });

    test("a picked date reruns the dashboard with that date as its text", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { nodes, hook } = setUp({ extra: [dayTile()] });
        await act(async () => { hook.result.current.opened("dash-1"); });
        expect(mockStart).not.toHaveBeenCalled();
        nodes[4].data.widgets = [{ ...day, value: "2027-06-21" }];

        await act(async () => { await hook.result.current.start(); });
        expect(mockStart).toHaveBeenCalledWith("dash-1", { param: { period: "Date" }, day: { day: "2027-06-21" } });
        expect(followed()).toMatchObject({ projectId: "dash-1", runId: "r1", token: "t1" });
    });

    test("back to the saved values, every node a run changed shows its saved output again", async () => {
        mockStart.mockResolvedValueOnce({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { outcomes, hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });
        const run = followed();
        run.emit({ kind: "step_finished", nodeId: "grid", status: "ok", output: { path: "art-1", dataType: "str" } });
        run.emit({ kind: "run_finished", status: "succeeded", ok: 1, failed: 0, skipped: 0, waiting: 0 });
        outcomes.showResult.mockClear();

        mockStart.mockResolvedValueOnce({ runId: null, token: null, joined: false, nodeIds: [] });
        await act(async () => { await hook.result.current.start(); });

        expect(outcomes.showResult).toHaveBeenCalledWith(
            "grid",
            { kind: "result", reply: { stdout: [], stderr: "", output: SAVED_GRID.output } },
            { live: false },
        );
        expect(mockFollow).toHaveBeenCalledTimes(1);
        expect(hook.result.current.active).toBe(false);
    });

    test("a run that could not start says why, and nothing waits on it", async () => {
        mockStart.mockRejectedValue(Object.assign(new Error("Too many runs from here at once"), { status: 429 }));
        const { showToast, hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });
        expect(showToast).toHaveBeenCalledWith("Too many runs from here at once", "warning");
        expect(hook.result.current.active).toBe(false);
        // A tile left with nothing says so, where "Computing..." would wait for nothing.
        expect(hook.result.current.stopped).toBe("Too many runs from here at once");
    });

    test("a run the page loses track of leaves the tiles saying so, not computing", async () => {
        let lose: (err: Error) => void = () => {};
        mockFollow.mockImplementation(() => new Promise((_resolve, reject) => { lose = reject; }));
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { showToast, hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });

        await act(async () => { lose(new Error("stream closed")); });

        const lost = "Lost track of this dashboard's run. Change a control to run it again.";
        expect(showToast).toHaveBeenCalledWith(lost, "warning");
        expect(hook.result.current.stopped).toBe(lost);
        expect(hook.result.current.active).toBe(false);
    });

    test("a step that fails on the server leaves the tiles naming it, with no node to open (owner, 10-25)", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });
        const run = followed();

        run.emit({
            kind: "step_finished", nodeId: "grid", status: "error",
            output: { path: "", dataType: "str" }, stderrTail: "KeyError: 'count'",
        });
        expect(hook.result.current.stopped).toBeNull();
        run.emit({ kind: "run_finished", status: "failed", ok: 0, failed: 1, skipped: 1, waiting: 0 });

        expect(hook.result.current.stopped).toBe('"grid" failed.');
        expect(hook.result.current.active).toBe(false);
    });

    test("a run the server stopped leaves the tiles saying so, not computing", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });

        followed().emit({ kind: "run_finished", status: "interrupted", ok: 0, failed: 0, skipped: 0, waiting: 0 });

        expect(hook.result.current.stopped).toBe("This dashboard's run was interrupted. Change a control to run it again.");
        expect(hook.result.current.active).toBe(false);
    });

    const gridFails = (run: ReturnType<typeof followed>) => {
        run.emit({
            kind: "step_finished", nodeId: "grid", status: "error",
            output: { path: "", dataType: "str" }, stderrTail: "KeyError: 'count'",
        });
        run.emit({ kind: "run_finished", status: "failed", ok: 0, failed: 1, skipped: 1, waiting: 0 });
    };

    test("a change whose step fails is told on the page too, since a tile that shows an output keeps it", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook, showToast } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });

        gridFails(followed());

        expect(showToast.mock.calls).toEqual([
            ['"grid" failed. The views that use it keep the results they had.', "error"],
        ]);
    });

    test("a change whose run the server stopped is told on the page too", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook, showToast } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });

        followed().emit({ kind: "run_finished", status: "interrupted", ok: 0, failed: 0, skipped: 0, waiting: 0 });

        expect(showToast.mock.calls).toEqual([
            ["This dashboard's run was interrupted. Change a control to run it again.", "warning"],
        ]);
    });

    test("a step that fails as the page opens is told by the tiles alone", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook, showToast } = setUp({ saved: [] });
        await act(async () => { hook.result.current.opened("dash-1"); });

        gridFails(followed());

        expect(hook.result.current.stopped).toBe('"grid" failed.');
        expect(showToast).not.toHaveBeenCalled();
    });

    test("a run that succeeds sets no reason", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });

        followed().emit({ kind: "run_finished", status: "succeeded", ok: 1, failed: 0, skipped: 0, waiting: 0 });

        expect(hook.result.current.stopped).toBeNull();
    });

    // Once a visitor changed a control, each later run brings what every step that differs from the saved dataflow made,
    // a run started by a chart's own menu too.
    describe("a result the nodes below hold already", () => {
        const HANDED_ON = { live: false };
        const SHOWN_ALONE = { live: false, handsOn: false };
        const gridStarts = { kind: "step_started", nodeId: "grid", startedAt: 1 };
        const gridMakes = (path: string) => ({ kind: "step_finished", nodeId: "grid", status: "ok", output: { path, dataType: "str" } });

        /** A dashboard on which a visitor changes controls, each change's run saying *events*, and how each result of Grid went. */
        async function visited() {
            const { outcomes, hook } = setUp();
            await act(async () => { hook.result.current.opened("dash-1"); });
            return {
                change: async (...events: any[]) => {
                    mockStart.mockResolvedValueOnce({ runId: "r", token: "t", joined: false, nodeIds: ["grid", "chart"] });
                    await act(async () => { await hook.result.current.start(); });
                    const run = followed();
                    events.forEach(run.emit);
                    run.emit({ kind: "run_finished", status: "succeeded", ok: 1, failed: 0, skipped: 0, waiting: 0 });
                },
                results: () => outcomes.showResult.mock.calls.map(([, change, how]) => [change.reply.output.path, how]),
            };
        }

        test("is shown on its node and handed on no more, until the node makes another", async () => {
            const page = await visited();
            await page.change(gridStarts, gridMakes("art-1"));
            await page.change(gridStarts, gridMakes("art-1"));
            await page.change(gridStarts, gridMakes("art-2"));
            await page.change(gridStarts, gridMakes("art-1"));
            expect(page.results()).toEqual([
                ["art-1", HANDED_ON], ["art-1", SHOWN_ALONE], ["art-2", HANDED_ON], ["art-1", HANDED_ON],
            ]);
        });

        test("nor is the saved output, which a run brings of a step the change did not reach", async () => {
            const page = await visited();
            await page.change(gridStarts, gridMakes("saved-grid"));
            expect(page.results()).toEqual([["saved-grid", SHOWN_ALONE]]);
        });

        test.each<[string, any[]]>([
            ["failed", [gridStarts, { kind: "step_finished", nodeId: "grid", status: "error", output: { path: "", dataType: "str" } }]],
            ["was left out", [{ kind: "step_finished", nodeId: "grid", status: "skipped", skipReason: '"param" failed.' }]],
            ["was stopped", [gridStarts, { kind: "step_finished", nodeId: "grid", status: "interrupted" }]],
            ["never ended", [gridStarts]],
        ])("is handed on again after a run in which its node %s", async (_what, events) => {
            const page = await visited();
            await page.change(gridStarts, gridMakes("art-1"));
            await page.change(...events);
            await page.change(gridStarts, gridMakes("art-1"));
            expect(page.results().filter(([path]) => path === "art-1")).toEqual([["art-1", HANDED_ON], ["art-1", HANDED_ON]]);
        });
    });

    const tableStarts = { kind: "step_started", nodeId: "table", startedAt: 1 };
    const tableEnds = (status: string, more = {}) => ({ kind: "step_finished", nodeId: "table", status, ...more });
    const gridFailed = {
        kind: "step_finished", nodeId: "grid", status: "error", output: { path: "", dataType: "str" }, stderrTail: "KeyError: 'count'",
    };
    const ended = (status: string) => ({ kind: "run_finished", status, ok: 0, failed: 0, skipped: 0, waiting: 0 });

    test.each<[string, any[], boolean]>([
        ["skipped its node below one that failed", [gridFailed, tableEnds("skipped", { skipReason: '"grid" failed.' }), ended("failed")], false],
        ["was stopped while its node ran", [tableStarts, tableEnds("interrupted"), ended("interrupted")], false],
        ["the page lost track of while its node ran", [tableStarts], true],
    ])("back to the saved values, a card shows its saved output again after a run that %s", async (_how, events, lost) => {
        let lose: (err: Error) => void = () => {};
        mockFollow.mockImplementation(() => new Promise((_resolve, reject) => { lose = reject; }));
        const savedTable = { nodeId: "table", output: { path: "saved-table", dataType: "dataframe" } };
        const { nodes, outcomes, hook } = setUp({
            saved: [SAVED_GRID, savedTable],
            extra: [{ id: "table", data: { nodeId: "table", dashboardPinned: true, code: "return input_0", widgets: [] } }],
            edges: [...EDGES, { id: "grid-table", source: "grid", target: "table" }],
        });
        await act(async () => { hook.result.current.opened("dash-1"); });
        nodes[0].data.widgets = [{ ...period, value: "Month" }];
        mockStart.mockResolvedValueOnce({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "table"] });
        await act(async () => { await hook.result.current.start(); });
        events.forEach(followed().emit);
        if (lost) await act(async () => { lose(new Error("stream closed")); });
        expect(hook.result.current.active).toBe(false);
        outcomes.showResult.mockClear();

        nodes[0].data.widgets = [{ ...period }];
        mockStart.mockResolvedValueOnce({ runId: null, token: null, joined: false, nodeIds: [] });
        await act(async () => { await hook.result.current.start(); });

        expect(outcomes.showResult).toHaveBeenCalledWith(
            "table",
            { kind: "result", reply: { stdout: [], stderr: "", output: savedTable.output } },
            { live: false },
        );
    });
});

describe("a step only a browser runs", () => {
    const finished = (status: string) => ({ kind: "run_finished", status, ok: 1, failed: 0, skipped: 0, waiting: 2 });

    /**
     * A change whose run leaves "gpu" to the page, with "after" waiting below
     * it. *runsGpu* plays the node: what playNodes would make of it. The page
     * opens on the outputs *saved*, when given.
     */
    async function aRunLeavingTheGpuStep(
        runsGpu: (outputs: any[], hooks: any) => void, extra: any[] = [], saved?: any[],
    ) {
        const box: { outputs: any[] } = { outputs: [] };
        const playNodes = jest.fn((_nodeIds: string[], hooks: any) => {
            runsGpu(box.outputs, hooks);
            return true;
        });
        const setup = setUp({ playNodes, extra, saved });
        box.outputs = setup.outputsRef.current;
        mockStart.mockResolvedValueOnce({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "gpu", "after"] });
        await act(async () => { setup.hook.result.current.opened("dash-1"); });
        setup.nodes[0].data.widgets = [{ ...period, value: "Month" }] as any;
        await act(async () => { await setup.hook.result.current.start(); });
        const run = followed();
        run.emit({ kind: "step_finished", nodeId: "grid", status: "ok", output: { path: "art-grid", dataType: "str" } });
        run.emit({ kind: "step_finished", nodeId: "gpu", status: "browser" });
        run.emit({ kind: "step_finished", nodeId: "after", status: "waiting", skipReason: "Waits for the canvas" });
        return { ...setup, run };
    }

    test("the page runs it, and the run starts again on what it made, with the same values and token", async () => {
        let askedWhilePlaying = false;
        const { hook, playNodes, run, outcomes } = await aRunLeavingTheGpuStep((outputs, hooks) => {
            askedWhilePlaying = askedOfPage("gpu");
            // The node sent its layers to the run itself, as an Autark node does.
            outputs.push({ nodeId: "gpu", output: { path: "page-1", dataType: "dict" } });
            hooks.onNodeDone("gpu", { failed: false });
            hooks.onFinish();
        });
        mockStart.mockResolvedValueOnce({ runId: "r2", token: "t1", joined: false, nodeIds: ["after"] });

        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(mockStart).toHaveBeenCalledTimes(2));

        expect(playNodes).toHaveBeenCalledWith(["gpu"], expect.anything());
        expect(askedWhilePlaying).toBe(true);
        expect(askedOfPage("gpu")).toBe(false);
        expect(mockStart).toHaveBeenLastCalledWith(
            "dash-1", { param: { period: "Month" } }, { token: "t1", browserOutputs: { gpu: "page-1" } },
        );
        // Waiting nodes keep what they show until the next run's steps land.
        expect(outcomes.showSkipped).not.toHaveBeenCalled();
        const next = followed();
        expect(next).toMatchObject({ projectId: "dash-1", runId: "r2", token: "t1" });
        expect(hook.result.current.active).toBe(true);

        next.emit({ kind: "step_finished", nodeId: "after", status: "ok", output: { path: "art-after", dataType: "str" } });
        next.emit(finished("succeeded"));
        expect(outcomes.showResult).toHaveBeenCalledWith("after", expect.objectContaining({ kind: "result" }), { live: false });
        expect(hook.result.current.active).toBe(false);
    });

    test("the page runs it once the results before it have reached its input, which they do a tick after they land", async () => {
        let reached = false;
        let reachedWhenPlayed: boolean | null = null;
        const playNodes = jest.fn((_nodeIds: string[], hooks: any) => {
            reachedWhenPlayed = reached;
            hooks.onFinish();
            return true;
        });
        const setup = setUp({ playNodes });
        // As useStepOutcomes hands a run's result down: a load's way, a tick later.
        setup.outcomes.showResult.mockImplementation(() => { setTimeout(() => { reached = true; }, 0); });
        mockStart.mockResolvedValueOnce({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "gpu", "after"] });
        await act(async () => { setup.hook.result.current.opened("dash-1"); });
        setup.nodes[0].data.widgets = [{ ...period, value: "Month" }] as any;
        await act(async () => { await setup.hook.result.current.start(); });
        const run = followed();
        // The whole stream at once, as a run that ended before the page read it.
        run.emit({ kind: "step_finished", nodeId: "grid", status: "ok", output: { path: "art-grid", dataType: "str" } });
        run.emit({ kind: "step_finished", nodeId: "gpu", status: "browser" });
        run.emit({ kind: "step_finished", nodeId: "after", status: "waiting", skipReason: "Waits for the canvas" });
        await act(async () => { run.emit(finished("needs_canvas")); });

        await waitFor(() => expect(playNodes).toHaveBeenCalledTimes(1));
        expect(reachedWhenPlayed).toBe(true);
    });

    test("rows the node holds on the page are sent to the run, and read back with the run's token", async () => {
        const rows = { dataType: "geodataframe", data: { type: "FeatureCollection", features: [] } };
        mockKeepStep.mockResolvedValue({ output: { path: "page-7", dataType: "dict" }, artifactIds: ["page-7"] });
        const { run } = await aRunLeavingTheGpuStep((outputs, hooks) => {
            // A Spatial Join hands its rows on as they are.
            outputs.push({ nodeId: "gpu", output: rows });
            hooks.onNodeDone("gpu", { failed: false });
            hooks.onFinish();
        });
        mockStart.mockResolvedValueOnce({ runId: "r2", token: "t1", joined: false, nodeIds: ["after"] });

        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(mockStart).toHaveBeenCalledTimes(2));

        expect(mockKeepStep).toHaveBeenCalledWith("dash-1", "r1", "t1", "gpu", rows);
        expect(mockStart.mock.calls[1][2]).toEqual({ token: "t1", browserOutputs: { gpu: "page-7" } });
        const read = dashboardRunRead("page-7", "get", new URLSearchParams({ fileName: "page-7" }));
        expect(read?.headers).toEqual({ "X-Curio-Run-Token": "t1" });
    });

    test("a step the page cannot run leaves the nodes below saying so, and nothing runs again", async () => {
        const { hook, run, outcomes, showToast } = await aRunLeavingTheGpuStep((_outputs, hooks) => {
            hooks.onNodeDone("gpu", { failed: true, message: "WebGPU is not available in this browser." });
            hooks.onFinish();
        });

        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(hook.result.current.active).toBe(false));

        expect(outcomes.showSkipped).toHaveBeenCalledWith("after", expect.stringContaining("could not run in this browser"));
        expect(mockStart).toHaveBeenCalledTimes(1);
        expect(mockKeepStep).not.toHaveBeenCalled();
        expect(showToast).not.toHaveBeenCalled();
        expect(askedOfPage("gpu")).toBe(false);
        // What a tile left with nothing says, in place of a node to run or open.
        expect(hook.result.current.stopped).toBe('"gpu" could not run in this browser.');
    });

    test("the step that could not run is named as its header names it", async () => {
        const gpu = {
            id: "gpu",
            data: { nodeId: "gpu", nodeType: "curio.builtin/autk-grammar@1", title: "Cast sun rays on the GPU" },
        };
        const { hook, run, outcomes } = await aRunLeavingTheGpuStep((_outputs, hooks) => {
            hooks.onNodeDone("gpu", { failed: true, message: "WebGPU is not available in this browser." });
            hooks.onFinish();
        }, [gpu]);

        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(hook.result.current.stopped).not.toBeNull());

        expect(hook.result.current.stopped).toBe('"Cast sun rays on the GPU" could not run in this browser.');
        expect(outcomes.showSkipped).toHaveBeenCalledWith(
            "after", 'No data yet: "Cast sun rays on the GPU" could not run in this browser.',
        );
    });

    // The step ran; it is the server that could not keep what it made (on a
    // loaded runner, run 42237534188, its store ran past the backend's 30 s).
    const NOT_KEPT = new Error("The sandbox did not respond within 30s on /artifact-sessions/store.");
    const RAN_NOT_KEPT = '"gpu" ran, but its result could not be kept. Change a control to run it again.';

    test("rows the server could not keep leave the nodes below saying so, not that the step could not run", async () => {
        const rows = { dataType: "geodataframe", data: { type: "FeatureCollection", features: [] } };
        mockKeepStep.mockRejectedValue(NOT_KEPT);
        const { hook, run, outcomes } = await aRunLeavingTheGpuStep((outputs, hooks) => {
            outputs.push({ nodeId: "gpu", output: rows });
            hooks.onNodeDone("gpu", { failed: false });
            hooks.onFinish();
        });

        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(hook.result.current.active).toBe(false));

        expect(hook.result.current.stopped).toBe(RAN_NOT_KEPT);
        expect(outcomes.showSkipped).toHaveBeenCalledWith("after", `No data yet: ${RAN_NOT_KEPT}`);
        expect(mockStart).toHaveBeenCalledTimes(1);
    });

    test("a node that sends its own result, which the server could not keep, is named the same way", async () => {
        mockKeepStep.mockRejectedValue(NOT_KEPT);
        const { hook, run } = await aRunLeavingTheGpuStep((_outputs, hooks) => {
            // As an Autark node does (autkLayerMaterialize.ts): the send is part of its run.
            keepPageResult("gpu", { dataType: "outputs", data: [] }).then(
                () => hooks.onNodeDone("gpu", { failed: false }),
                (error: Error) => hooks.onNodeDone("gpu", { failed: true, message: error.message }),
            ).finally(() => hooks.onFinish());
        });

        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(hook.result.current.active).toBe(false));

        expect(hook.result.current.stopped).toBe(RAN_NOT_KEPT);
    });

    /** What apiFetch refuses a keep with: the answer it read, and its words when the answer said why. */
    const refused = (status: number, body: { error?: string }) =>
        Object.assign(new Error(body.error || `HTTP ${status}`), { status, body });
    // The store could not write the result's table now (runs/viewer.py's keep_tab_result).
    const NOT_WRITTEN_NOW = "This node's output could not be written now: No space left on device";
    /** The page's two ways to send what the step made: rows the node holds, or the node's own send, as an Autark node's. */
    const SENDS: Record<string, (outputs: any[], hooks: any) => void> = {
        "rows the node holds": (outputs, hooks) => {
            outputs.push({ nodeId: "gpu", output: { dataType: "geodataframe", data: { type: "FeatureCollection", features: [] } } });
            hooks.onNodeDone("gpu", { failed: false });
            hooks.onFinish();
        },
        "a node's own send": (_outputs, hooks) => {
            keepPageResult("gpu", { dataType: "outputs", data: [] }).then(
                () => hooks.onNodeDone("gpu", { failed: false }),
                (error: Error) => hooks.onNodeDone("gpu", { failed: true, message: error.message }),
            ).finally(() => hooks.onFinish());
        },
    };

    test.each<[string, string, Error, string]>(
        Object.keys(SENDS).flatMap((sent): [string, string, Error, string][] => [
            [sent, "says why, in its words", refused(503, { error: NOT_WRITTEN_NOW }),
                `"gpu" ran, but its result could not be kept: ${NOT_WRITTEN_NOW}`],
            [sent, "says nothing, in the page's own", refused(504, {}), RAN_NOT_KEPT],
        ]),
    )("%s the server could not keep, whose answer %s, leaves the nodes below saying so", async (sent, _answer, error, why) => {
        mockKeepStep.mockRejectedValue(error);
        const { hook, run, outcomes } = await aRunLeavingTheGpuStep(SENDS[sent]);

        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(hook.result.current.active).toBe(false));

        expect(mockKeepStep).toHaveBeenCalledTimes(1);
        expect(hook.result.current.stopped).toBe(why);
        expect(outcomes.showSkipped).toHaveBeenCalledWith("after", `No data yet: ${why}`);
        expect(mockStart).toHaveBeenCalledTimes(1);
    });

    test("the next start clears why the last run stopped", async () => {
        const { hook, run } = await aRunLeavingTheGpuStep((_outputs, hooks) => {
            hooks.onNodeDone("gpu", { failed: true, message: "WebGPU is not available in this browser." });
            hooks.onFinish();
        });
        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(hook.result.current.stopped).not.toBeNull());

        mockStart.mockResolvedValueOnce({ runId: "r2", token: "t2", joined: false, nodeIds: ["grid"] });
        await act(async () => { await hook.result.current.start(); });

        expect(hook.result.current.stopped).toBeNull();
        expect(hook.result.current.active).toBe(true);
    });

    test("a step only a tile reads is played though the run ends succeeded, and its start runs nothing more", async () => {
        const box: { outputs: any[] } = { outputs: [] };
        const playNodes = jest.fn((_nodeIds: string[], hooks: any) => {
            box.outputs.push({ nodeId: "gpu", output: { path: "page-1", dataType: "dict" } });
            hooks.onNodeDone("gpu", { failed: false });
            hooks.onFinish();
            return true;
        });
        const setup = setUp({ playNodes });
        box.outputs = setup.outputsRef.current;
        mockStart.mockResolvedValueOnce({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "gpu"] });
        await act(async () => { setup.hook.result.current.opened("dash-1"); });
        setup.nodes[0].data.widgets = [{ ...period, value: "Month" }] as any;
        await act(async () => { await setup.hook.result.current.start(); });
        const run = followed();
        run.emit({ kind: "step_finished", nodeId: "grid", status: "ok", output: { path: "art-grid", dataType: "str" } });
        run.emit({ kind: "step_finished", nodeId: "gpu", status: "browser" });
        // The page's result is the tile's: the server has nothing more to run.
        mockStart.mockResolvedValueOnce({ runId: null, token: null, joined: false, nodeIds: [] });

        // Nothing on the server waits on the step, so the run ends succeeded.
        await act(async () => {
            run.emit({ kind: "run_finished", status: "succeeded", ok: 1, failed: 0, skipped: 0, waiting: 0 });
        });
        await waitFor(() => expect(mockStart).toHaveBeenCalledTimes(2));

        expect(playNodes).toHaveBeenCalledWith(["gpu"], expect.anything());
        expect(mockStart).toHaveBeenLastCalledWith(
            "dash-1", { param: { period: "Month" } }, { token: "t1", browserOutputs: { gpu: "page-1" } },
        );
        await waitFor(() => expect(setup.hook.result.current.active).toBe(false));
        expect(setup.hook.result.current.stopped).toBeNull();
    });

    test("back to the saved values, a step the page ran shows its saved output again too", async () => {
        const { nodes, hook, run, outcomes } = await aRunLeavingTheGpuStep((outputs, hooks) => {
            const shown = outputs.findIndex(({ nodeId }) => nodeId === "gpu");
            outputs[shown] = { nodeId: "gpu", output: { path: "page-1", dataType: "dict" } };
            hooks.onNodeDone("gpu", { failed: false });
            hooks.onFinish();
        }, [], [SAVED_GRID, { nodeId: "gpu", output: { path: "saved-gpu", dataType: "dict" } }]);
        mockStart.mockResolvedValue({ runId: null, token: null, joined: false, nodeIds: [] });
        await act(async () => { run.emit(finished("succeeded")); });
        await waitFor(() => expect(hook.result.current.active).toBe(false));
        expect(mockStart.mock.calls[1][2]).toEqual({ token: "t1", browserOutputs: { gpu: "page-1" } });
        outcomes.showResult.mockClear();

        nodes[0].data.widgets = [{ ...period }] as any;
        await act(async () => { await hook.result.current.start(); });

        expect(mockStart.mock.calls[2]).toEqual(["dash-1", { param: { period: "Date" } }]);
        expect(outcomes.showResult.mock.calls.map(([nodeId, change]) => [nodeId, change.reply.output.path])).toEqual([
            ["grid", "saved-grid"], ["gpu", "saved-gpu"],
        ]);
    });

    test("and so do a step the page could not run and the node that waited for it", async () => {
        const saved = ["gpu", "after"].map((nodeId) => ({ nodeId, output: { path: `saved-${nodeId}`, dataType: "dict" } }));
        const { nodes, hook, run, outcomes } = await aRunLeavingTheGpuStep((_outputs, hooks) => {
            hooks.onNodeDone("gpu", { failed: true, message: "WebGPU is not available in this browser." });
            hooks.onFinish();
        }, [], [SAVED_GRID, ...saved]);
        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(hook.result.current.active).toBe(false));
        expect(outcomes.showSkipped).toHaveBeenCalledWith("after", expect.stringContaining("could not run in this browser"));
        outcomes.showResult.mockClear();

        nodes[0].data.widgets = [{ ...period }] as any;
        mockStart.mockResolvedValueOnce({ runId: null, token: null, joined: false, nodeIds: [] });
        await act(async () => { await hook.result.current.start(); });

        expect(outcomes.showResult.mock.calls.map(([nodeId, change]) => [nodeId, change.reply.output.path])).toEqual([
            ["grid", "saved-grid"], ["gpu", "saved-gpu"], ["after", "saved-after"],
        ]);
    });

    test("a run that cannot go on from the page's step leaves the tiles saying why, not computing", async () => {
        const { hook, run, showToast } = await aRunLeavingTheGpuStep((outputs, hooks) => {
            outputs.push({ nodeId: "gpu", output: { path: "page-1", dataType: "dict" } });
            hooks.onNodeDone("gpu", { failed: false });
            hooks.onFinish();
        });
        mockStart.mockRejectedValueOnce(new Error("This run's token has expired."));

        await act(async () => { run.emit(finished("needs_canvas")); });
        await waitFor(() => expect(hook.result.current.active).toBe(false));

        expect(showToast).toHaveBeenCalledWith("This run's token has expired.", "error");
        expect(hook.result.current.stopped).toBe("This run's token has expired.");
    });
});

describe("four steps only a browser runs, two to a scenario", () => {
    // As two scenarios of two GPU steps leave them, none below another; each
    // scenario's step below them waits for its own two.
    const GPU_STEPS = ["gpu-a1", "gpu-a2", "gpu-b1", "gpu-b2"];
    const BELOW = ["after-a", "after-b"];
    const LAYERS = { dataType: "outputs", data: [{ type: "FeatureCollection", features: [] }] };

    /**
     * A change whose run leaves the four GPU steps to the page, with the steps
     * below them waiting. The page plays them, and the test finishes each one
     * when it likes: *sends* as an Autark node a run asked the page for does,
     * handing its layers to the run (toPoolOutput), and *cannotRun* as one in
     * a browser without WebGPU does.
     */
    async function aRunLeavingFourGpuSteps() {
        let hooks: any = null;
        const playNodes = jest.fn((_nodeIds: string[], given: any) => {
            hooks = given;
            return true;
        });
        mockKeepStep.mockImplementation(async (_projectId: string, _runId: string, _token: string, nodeId: string) => ({
            output: { path: `page-${nodeId}`, dataType: "dict" }, artifactIds: [`page-${nodeId}`],
        }));
        const setup = setUp({ playNodes });
        mockStart.mockResolvedValueOnce({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", ...GPU_STEPS, ...BELOW] });
        await act(async () => { setup.hook.result.current.opened("dash-1"); });
        setup.nodes[0].data.widgets = [{ ...period, value: "Month" }] as any;
        await act(async () => { await setup.hook.result.current.start(); });
        const run = followed();
        run.emit({ kind: "step_finished", nodeId: "grid", status: "ok", output: { path: "art-grid", dataType: "str" } });
        for (const nodeId of GPU_STEPS) run.emit({ kind: "step_finished", nodeId, status: "browser" });
        for (const nodeId of BELOW) {
            run.emit({ kind: "step_finished", nodeId, status: "waiting", skipReason: "Waits for the canvas" });
        }
        await act(async () => {
            run.emit({ kind: "run_finished", status: "needs_canvas", ok: 1, failed: 0, skipped: 0, waiting: BELOW.length });
        });
        // The page plays them a tick after the run hands them over.
        await waitFor(() => expect(playNodes).toHaveBeenCalledTimes(1));

        const sends = async (nodeId: string) => {
            const kept = await keepPageResult(nodeId, LAYERS);
            setup.outputsRef.current.push({ nodeId, output: kept });
            hooks.onNodeDone(nodeId, { failed: false });
        };
        const cannotRun = (nodeId: string) => {
            hooks.onNodeDone(nodeId, { failed: true, message: "WebGPU is not available in this browser." });
        };
        const finishPlaying = () => hooks.onFinish();
        return { ...setup, run, sends, cannotRun, finishPlaying };
    }

    test("the page plays all four, sends each one's result, and starts the run again once, after the last", async () => {
        const { hook, playNodes, outcomes, sends, finishPlaying } = await aRunLeavingFourGpuSteps();
        mockStart.mockResolvedValueOnce({ runId: "r2", token: "t1", joined: false, nodeIds: BELOW });

        expect(playNodes).toHaveBeenCalledWith(GPU_STEPS, expect.anything());
        expect(GPU_STEPS.every((nodeId) => askedOfPage(nodeId))).toBe(true);
        // They finish in any order: the run waits for the last, and the tiles below with it.
        for (const nodeId of ["gpu-b2", "gpu-a1", "gpu-b1"]) {
            await act(async () => { await sends(nodeId); });
            expect(mockStart).toHaveBeenCalledTimes(1);
            expect(hook.result.current.active).toBe(true);
            expect(hook.result.current.stopped).toBeNull();
        }
        await act(async () => {
            await sends("gpu-a2");
            finishPlaying();
        });
        await waitFor(() => expect(mockFollow).toHaveBeenCalledTimes(2));

        expect(mockKeepStep.mock.calls).toEqual(
            ["gpu-b2", "gpu-a1", "gpu-b1", "gpu-a2"].map((nodeId) => ["dash-1", "r1", "t1", nodeId, LAYERS]),
        );
        expect(mockStart).toHaveBeenCalledTimes(2);
        expect(mockStart).toHaveBeenLastCalledWith("dash-1", { param: { period: "Month" } }, {
            token: "t1",
            browserOutputs: {
                "gpu-a1": "page-gpu-a1", "gpu-a2": "page-gpu-a2", "gpu-b1": "page-gpu-b1", "gpu-b2": "page-gpu-b2",
            },
        });
        expect(GPU_STEPS.some((nodeId) => askedOfPage(nodeId))).toBe(false);
        // Nothing reached the steps below: they wait for the next run's steps.
        expect(outcomes.showSkipped).not.toHaveBeenCalled();
        expect(outcomes.showResult.mock.calls.filter((call) => BELOW.includes(call[0]))).toEqual([]);
        const next = followed();
        expect(next).toMatchObject({ projectId: "dash-1", runId: "r2", token: "t1" });
        expect(hook.result.current.active).toBe(true);

        for (const nodeId of BELOW) {
            next.emit({ kind: "step_finished", nodeId, status: "ok", output: { path: `art-${nodeId}`, dataType: "str" } });
        }
        next.emit({ kind: "run_finished", status: "succeeded", ok: BELOW.length, failed: 0, skipped: 0, waiting: 0 });
        for (const nodeId of BELOW) {
            expect(outcomes.showResult).toHaveBeenCalledWith(nodeId, expect.objectContaining({ kind: "result" }), { live: false });
        }
        expect(hook.result.current.active).toBe(false);
        expect(mockStart).toHaveBeenCalledTimes(2);
        expect(playNodes).toHaveBeenCalledTimes(1);
    });

    test.each<[string, string[]]>([
        ["one of the four", ["gpu-b1"]],
        ["all four, as in a browser without WebGPU", GPU_STEPS],
    ])("a GPU step that cannot run here (%s) leaves the nodes below naming it, and nothing runs again", async (_case, cannot) => {
        const { hook, outcomes, showToast, sends, cannotRun, finishPlaying } = await aRunLeavingFourGpuSteps();

        await act(async () => {
            for (const nodeId of GPU_STEPS) {
                if (cannot.includes(nodeId)) cannotRun(nodeId);
                else await sends(nodeId);
            }
            finishPlaying();
        });
        await waitFor(() => expect(hook.result.current.active).toBe(false));

        // The first step that reported it could not run, by name.
        const why = `"${cannot[0]}" could not run in this browser.`;
        expect(hook.result.current.stopped).toBe(why);
        for (const nodeId of BELOW) expect(outcomes.showSkipped).toHaveBeenCalledWith(nodeId, `No data yet: ${why}`);
        expect(mockStart).toHaveBeenCalledTimes(1);
        expect(mockFollow).toHaveBeenCalledTimes(1);
        expect(showToast).not.toHaveBeenCalled();
        expect(GPU_STEPS.some((nodeId) => askedOfPage(nodeId))).toBe(false);
    });
});

/**
 * Depth, a Python node, makes a raster, and Flood, an Autark node, hands it on
 * by its name to the map. The map reads Flood's saved output, and can be told
 * that the raster it names is gone. Each tile that draws says to the page which
 * outputs those are once it has drawn, and null while it has yet to
 * (UniversalNode); the server decides what is made again.
 */
describe("a raster that is gone, which an Autark node handed on by its name", () => {
    const AUTARK = "curio.builtin/autk-grammar@1";
    const VALUES = { param: { period: "Date" } };
    const MONTH = { param: { period: "Month" } };
    const AGAIN = { again: ["saved-flood"] };
    const STARTED = { runId: "r1", token: "t1", joined: false, nodeIds: ["depth", "flood"] };
    const NOTHING_TO_RUN = { runId: null, token: null, joined: false, nodeIds: [] };

    const node = (id: string, data: object = {}) => ({ id, data: { nodeId: id, ...data } });
    const autark = (id: string, document: object, data: object = {}) =>
        ({ ...node(id, { nodeType: AUTARK, code: JSON.stringify(document), ...data }), type: AUTARK });
    /** An Autark node that computes, and one that only draws its input, pinned. */
    const step = (id: string) => autark(id, { compute: [{ dataRef: "input_0" }] });
    const map = (id: string) => autark(id, { map: { layerRefs: [{ dataRef: "input_0" }] } }, { dashboardPinned: true });
    const feeds = (source: string, target: string) => ({ id: `${source}-${target}`, source, target });
    const savedOf = (nodeId: string) => ({ nodeId, output: { path: `saved-${nodeId}`, dataType: "dict" } });
    const ended = (status: string) => ({ kind: "run_finished", status, ok: 1, failed: 0, skipped: 0, waiting: 0 });
    /** Long enough for the page to ask, which it does in a moment of its own. */
    const aMoment = () => act(async () => { await new Promise<void>((resolve) => setTimeout(resolve, 0)); });

    /**
     * A dashboard open on its saved outputs. Its chart reads Grid, and a brush
     * on the map reaches it; the map reads the last of *through*, the Autark
     * nodes the raster goes through, and the tiles *beside* it read that node
     * too. The page plays a step of a run into an output of its own, unless
     * *browser* says that it cannot. The map hands on what it read, as it came,
     * once it drew.
     */
    async function open({ through = ["flood"], beside = [], saved }: { through?: string[]; beside?: any[]; saved?: any[] } = {}) {
        const browser = { cannotRun: false };
        const quiet: boolean[] = [];
        const last = through[through.length - 1];
        const handsOn = (nodeId: string, output: any) => {
            page.outputsRef.current = [
                ...page.outputsRef.current.filter((shown) => shown.nodeId !== nodeId), { nodeId, output },
            ];
        };
        const playNodes = jest.fn((nodeIds: string[], hooks: any) => {
            for (const nodeId of nodeIds) {
                quiet.push(askedQuietly(nodeId));
                if (!browser.cannotRun) handsOn(nodeId, { path: `page-${nodeId}`, dataType: "dict" });
                hooks.onNodeDone(nodeId, { failed: browser.cannotRun, message: browser.cannotRun ? "no WebGPU" : undefined });
            }
            hooks.onFinish();
            return true;
        });
        const page = setUp({
            saved: saved ?? [SAVED_GRID, ...through.map(savedOf)],
            playNodes,
            extra: [node("depth"), ...through.map(step), map("map"), ...beside],
            edges: [
                ...EDGES,
                ...["depth", ...through].slice(0, -1).map((source, at) => feeds(source, through[at])),
                ...["map", ...beside.map(({ id }) => id)].map((id) => feeds(last, id)),
                { ...feeds("map", "chart"), sourceHandle: "in/out", targetHandle: "in/out" },
            ],
        });
        const tells = async (nodeId: string, gone: string[] | null) => {
            if (nodeId === "map" && gone) {
                handsOn("map", page.outputsRef.current.find((shown) => shown.nodeId === last)?.output);
            }
            act(() => { page.hook.result.current.drawn(nodeId, gone); });
            await aMoment();
        };
        await act(async () => { page.hook.result.current.opened("dash-1"); });
        return { ...page, browser, quiet, tells, last };
    }
    type Page = Awaited<ReturnType<typeof open>>;

    /** Every tile has drawn, the map its other layers. */
    const everyTileDrew = async (page: Page) => {
        await page.tells("chart", []);
        await page.tells("map", [`saved-${page.last}`]);
    };
    /** The run the page asked for as every tile had drawn. */
    const theRunAskedFor = async (page: Page) => {
        mockStart.mockResolvedValueOnce(STARTED);
        await everyTileDrew(page);
        return followed();
    };
    const depthIsMade = { kind: "step_finished", nodeId: "depth", status: "ok", output: { path: "art-depth", dataType: "raster" } };
    const isThePages = (nodeId: string) => ({ kind: "step_finished", nodeId, status: "browser" });
    /** *run* makes Depth again, the page Flood, and the map draws what came. */
    const madeAgain = async (page: Page, run: ReturnType<typeof followed>) => {
        mockStart.mockResolvedValueOnce(NOTHING_TO_RUN);
        run.emit(depthIsMade);
        run.emit(isThePages("flood"));
        await act(async () => { run.emit(ended("succeeded")); });
        await waitFor(() => expect(page.hook.result.current.active).toBe(false));
        await page.tells("map", []);
    };
    /** A control the visitor changes, once the change settled. */
    const picksMonth = async (page: Page) => {
        page.nodes[0].data.widgets = [{ ...period, value: "Month" }] as any;
        await act(async () => { await page.hook.result.current.start(); });
    };

    test("is asked for again once every tile has drawn, one time, by a start that names the output", async () => {
        const page = await open();
        await page.tells("chart", null);
        await page.tells("map", null);
        // The map drew its other layers. The chart has yet to draw, and a run would hold it back.
        await page.tells("map", ["saved-flood"]);
        // It draws, and begins another drawing at once: its input came meanwhile.
        act(() => {
            page.hook.result.current.drawn("chart", []);
            page.hook.result.current.drawn("chart", null);
        });
        await aMoment();
        expect(mockStart).not.toHaveBeenCalled();

        mockStart.mockResolvedValueOnce(STARTED);
        await page.tells("chart", []);
        expect(mockStart.mock.calls).toEqual([["dash-1", VALUES, AGAIN]]);
        expect(followed()).toMatchObject({ projectId: "dash-1", runId: "r1", token: "t1" });

        // The page plays Flood, which says nothing if it fails, and the run goes on from what it made.
        await madeAgain(page, followed());
        expect(page.quiet).toEqual([true]);
        expect(mockStart.mock.calls.slice(1)).toEqual([
            ["dash-1", VALUES, { token: "t1", browserOutputs: { flood: "page-flood" }, ...AGAIN }],
        ]);
        // Gone once more, the map goes without it.
        await page.tells("map", ["page-flood"]);
        await page.tells("map", ["saved-flood"]);
        expect(mockStart).toHaveBeenCalledTimes(2);
        expect(page.showToast).not.toHaveBeenCalled();
    });

    test.each<[string, any, string[] | undefined, number]>([
        ["is not asked for with a chart of the same rows beside the map, which keeps them", node("rows", { dashboardPinned: true }), [], 0],
        ["nor with a table of them, which tells the page nothing", node("rows", { dashboardPinned: true }), undefined, 0],
        ["is asked for once a second map of it was told so too", map("rows"), ["saved-flood"], 1],
        ["and with a code node's controls beside the map, which draw none of it",
            { ...node("rows", { dashboardPinned: true, widgets: [{ ...day }] }), type: NodeType.PYTHON_COMPUTATION }, undefined, 1],
    ])("%s", async (_what, tile, told, starts) => {
        const page = await open({ beside: [tile] });
        mockStart.mockResolvedValue(STARTED);
        await everyTileDrew(page);
        if (told) await page.tells("rows", told);
        expect(mockStart).toHaveBeenCalledTimes(starts);
        expect(page.outcomes.showResult).not.toHaveBeenCalled();
    });

    test("is named by each later start too, or a change of another control would put the saved output back", async () => {
        const page = await open();
        await madeAgain(page, await theRunAskedFor(page));
        mockStart.mockClear();

        mockStart.mockResolvedValueOnce({ runId: "r2", token: "t2", joined: false, nodeIds: ["grid", "depth", "flood"] });
        await picksMonth(page);
        await madeAgain(page, followed());

        expect(mockStart.mock.calls).toEqual([
            ["dash-1", MONTH, AGAIN],
            ["dash-1", MONTH, { token: "t2", browserOutputs: { flood: "page-flood" }, ...AGAIN }],
        ]);
        expect(page.outcomes.showResult.mock.calls.map(([nodeId, change]) => [nodeId, change.reply.output.path])).toEqual([
            ["depth", "art-depth"], ["depth", "art-depth"],
        ]);
        // The visitor's own run says it when a step of it fails.
        expect(page.quiet).toEqual([true, false]);
    });

    test("comes through two Autark nodes in a row, each played on what the one above made, every start naming the output", async () => {
        const page = await open({ through: ["flood", "lanes"] });
        const run = await theRunAskedFor(page);
        run.emit(depthIsMade);
        run.emit(isThePages("flood"));
        run.emit({ kind: "step_finished", nodeId: "lanes", status: "waiting", skipReason: "Waits for the canvas" });
        mockStart.mockResolvedValueOnce({ runId: "r2", token: "t1", joined: false, nodeIds: ["lanes"] });
        await act(async () => { run.emit(ended("needs_canvas")); });
        await waitFor(() => expect(mockFollow).toHaveBeenCalledTimes(2));
        const next = followed();
        next.emit(isThePages("lanes"));
        mockStart.mockResolvedValueOnce(NOTHING_TO_RUN);
        await act(async () => { next.emit(ended("succeeded")); });
        await waitFor(() => expect(page.hook.result.current.active).toBe(false));

        const again = ["saved-lanes"];
        expect(mockStart.mock.calls).toEqual([
            ["dash-1", VALUES, { again }],
            ["dash-1", VALUES, { token: "t1", browserOutputs: { flood: "page-flood" }, again }],
            ["dash-1", VALUES, { token: "t1", browserOutputs: { flood: "page-flood", lanes: "page-lanes" }, again }],
        ]);
        expect(page.playNodes.mock.calls.map(([nodeIds]) => nodeIds)).toEqual([["flood"], ["lanes"]]);
        expect(page.quiet).toEqual([true, true]);
        expect(page.outcomes.showSkipped).not.toHaveBeenCalled();
    });

    test("waits for the run of a control changed before that, which goes as it would, and is asked for once it ended", async () => {
        const page = await open();
        await page.tells("chart", null);
        await page.tells("map", ["saved-flood"]);
        mockStart.mockResolvedValueOnce({ runId: "r0", token: "t0", joined: false, nodeIds: ["grid"] });
        await picksMonth(page);
        await page.tells("chart", []);
        expect(mockStart.mock.calls).toEqual([["dash-1", MONTH]]);

        mockStart.mockResolvedValueOnce(STARTED);
        followed().emit(ended("succeeded"));
        await aMoment();
        expect(mockStart.mock.calls.slice(1)).toEqual([["dash-1", MONTH, AGAIN]]);
    });

    test("does not wait for a tile left with nothing, whose reason stays", async () => {
        // Grid has no saved output: the page runs it as it opens, and it fails.
        mockStart.mockResolvedValueOnce({ runId: "r0", token: "t0", joined: false, nodeIds: ["grid"] });
        const page = await open({ saved: [savedOf("flood")] });
        await page.tells("chart", null);
        await page.tells("map", null);
        const opening = followed();
        opening.emit({ kind: "step_finished", nodeId: "grid", status: "error", output: { path: "", dataType: "str" }, stderrTail: "KeyError" });
        opening.emit(ended("failed"));
        await aMoment();
        // The run held the map back: it has yet to draw.
        expect(mockStart).toHaveBeenCalledTimes(1);

        mockStart.mockResolvedValueOnce(STARTED);
        await page.tells("map", ["saved-flood"]);
        expect(mockStart.mock.calls.slice(1)).toEqual([["dash-1", VALUES, AGAIN]]);
        expect(page.hook.result.current.stopped).toBe('"grid" failed.');
    });

    /**
     * Each way the run can come to nothing, and what the next change names:
     * the output, unless a run could not make it again.
     */
    const COMES_TO_NOTHING: [string, (page: Page) => Promise<void>, object[]][] = [
        ["the server refuses the start", async (page) => {
            mockStart.mockRejectedValueOnce(Object.assign(new Error("Too many runs from here at once"), { status: 429 }));
            await everyTileDrew(page);
        }, [AGAIN]],
        ["the server finds nothing to make again", async (page) => {
            mockStart.mockResolvedValueOnce(NOTHING_TO_RUN);
            await everyTileDrew(page);
        }, [AGAIN]],
        ["Depth fails", async (page) => {
            const run = await theRunAskedFor(page);
            run.emit({ kind: "step_started", nodeId: "depth", startedAt: 1 });
            run.emit({ kind: "step_finished", nodeId: "depth", status: "error", output: { path: "", dataType: "str" }, stderrTail: "KeyError" });
            run.emit({ kind: "step_finished", nodeId: "flood", status: "skipped", skipReason: "Depth failed" });
            run.emit(ended("failed"));
        }, []],
        ["the server stops the run", async (page) => {
            const run = await theRunAskedFor(page);
            run.emit({ kind: "step_started", nodeId: "depth", startedAt: 1 });
            run.emit({ kind: "step_finished", nodeId: "depth", status: "interrupted" });
            run.emit(ended("interrupted"));
        }, []],
        ["the page loses track of the run", async (page) => {
            let lose: (err: Error) => void = () => {};
            mockFollow.mockImplementationOnce(() => new Promise((_resolve, reject) => { lose = reject; }));
            await theRunAskedFor(page);
            await act(async () => { lose(new Error("stream closed")); });
        }, []],
        ["the page cannot run Flood", async (page) => {
            page.browser.cannotRun = true;
            const run = await theRunAskedFor(page);
            run.emit(isThePages("flood"));
            run.emit({ kind: "step_finished", nodeId: "after", status: "waiting", skipReason: "Waits for the canvas" });
            await act(async () => { run.emit(ended("needs_canvas")); });
        }, []],
        ["the server refuses the start after the page's part", async (page) => {
            const run = await theRunAskedFor(page);
            run.emit(isThePages("flood"));
            mockStart.mockRejectedValueOnce(new Error("This run's token has expired."));
            await act(async () => { run.emit(ended("succeeded")); });
        }, [AGAIN]],
    ];

    test.each(COMES_TO_NOTHING)("when %s, the page stays as it was, says nothing, and asks no second time", async (_how, comes, named) => {
        const page = await open();
        await comes(page);
        await waitFor(() => expect(page.hook.result.current.active).toBe(false));

        expect(page.showToast).not.toHaveBeenCalled();
        expect(page.hook.result.current.stopped).toBeNull();
        expect(page.outcomes.showOnNode).not.toHaveBeenCalled();
        expect(page.outcomes.showSkipped).not.toHaveBeenCalled();
        expect(page.outcomes.showResult).not.toHaveBeenCalled();
        mockStart.mockClear();
        await page.tells("map", ["saved-flood"]);
        expect(mockStart).not.toHaveBeenCalled();

        mockStart.mockResolvedValueOnce(NOTHING_TO_RUN);
        await picksMonth(page);
        expect(mockStart.mock.calls).toEqual([["dash-1", MONTH, ...named]]);
    });
});

/**
 * A step whose node downloads what it reads on its first use says how far it
 * has come, as its progress. The node is often hidden on a dashboard, so the
 * page keeps what each step says, by node, for the tiles below it to say on a
 * line under "Computing..." (useGrammarInputState), until the downloads are over.
 */
describe("a step's downloads on first use", () => {
    const MESSAGE = "Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)";
    // What the page keeps, whatever the types of the code under test name.
    const downloads = (hook: { result: { current: unknown } }) => (hook.result.current as any).downloads;

    test("are kept by node while the step says them, for the tiles below, and taken away once over", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });
        const run = followed();
        expect(downloads(hook)).toEqual({});

        run.emit({ kind: "step_started", nodeId: "grid", startedAt: 1 });
        run.emit({ kind: "step_progress", nodeId: "grid", message: MESSAGE, done: 1210000000, total: 3440000000 });
        expect(downloads(hook)).toEqual({ grid: MESSAGE });
        // The downloads over, the node runs: nothing more to say.
        run.emit({ kind: "step_progress", nodeId: "grid", message: "" });
        expect(downloads(hook)).toEqual({});

        // A step's outcome ends what it said.
        run.emit({ kind: "step_progress", nodeId: "grid", message: MESSAGE });
        run.emit({ kind: "step_finished", nodeId: "grid", status: "ok", output: { path: "art-1", dataType: "str" } });
        expect(downloads(hook)).toEqual({});
    });

    test("end with the run, however it ends", async () => {
        mockStart.mockResolvedValue({ runId: "r1", token: "t1", joined: false, nodeIds: ["grid", "chart"] });
        const { hook } = setUp();
        await act(async () => { hook.result.current.opened("dash-1"); });
        await act(async () => { await hook.result.current.start(); });
        const run = followed();
        run.emit({ kind: "step_started", nodeId: "grid", startedAt: 1 });
        run.emit({ kind: "step_progress", nodeId: "grid", message: MESSAGE });
        expect(downloads(hook)).toEqual({ grid: MESSAGE });

        run.emit({ kind: "run_finished", status: "cancelled", ok: 0, failed: 0, skipped: 0, waiting: 0 });
        expect(hook.result.current.active).toBe(false);
        expect(downloads(hook)).toEqual({});
    });
});
