/**
 * What a result of a run on the server does to its node and to the nodes below
 * it (providers/flow/useStepOutcomes): it is shown on the node, and, restored as
 * a load restores an output, passed downstream, unless the nodes below hold it
 * already (`handsOn: false`): then it is shown, and nothing below draws again.
 */
import { renderHook } from "@testing-library/react";

import { useStepOutcomes } from "../../providers/flow/useStepOutcomes";

function setUp() {
    const grid = { id: "grid", data: { nodeId: "grid", code: "return 1" } };
    let nodes: any[] = [grid];
    let outputs: any[] = [{ nodeId: "grid", output: { path: "art-0" } }];
    const calls = { hydrateRestoredOutputs: jest.fn(), executed: jest.fn(), errored: jest.fn(), applyNewOutput: jest.fn() };
    const { result } = renderHook(() => useStepOutcomes({
        reactFlow: { getNode: (id: string) => nodes.find((node) => node.id === id) } as any,
        setNodes: ((change: any) => { nodes = change(nodes); }) as any,
        setOutputs: ((change: any) => { outputs = change(outputs); }) as any,
        applyNewOutput: calls.applyNewOutput,
        hydrateRestoredOutputs: calls.hydrateRestoredOutputs,
        markNodeExecutedRef: { current: calls.executed },
        markNodeErroredRef: { current: calls.errored },
        workflowNameRef: { current: "wf" },
        nodeExecProv: jest.fn(),
    }));
    return { showResult: result.current.showResult, calls, shown: () => nodes[0].data.serverOutput?.output, outputs: () => outputs };
}

const made = (path: string) => ({ kind: "result" as const, reply: { stdout: ["made it"], stderr: "", output: { path, dataType: "str" } } });

test("a restored result is shown on its node and passed downstream", () => {
    const { showResult, calls, shown, outputs } = setUp();
    showResult("grid", made("art-1"), { live: false });
    expect(shown()).toMatchObject({ code: "success", content: expect.stringContaining("made it") });
    expect(calls.executed).toHaveBeenCalledWith("grid");
    expect(outputs()).toEqual([{ nodeId: "grid", output: { path: "art-1", dataType: "str" } }]);
    expect(calls.hydrateRestoredOutputs).toHaveBeenCalledWith([{ nodeId: "grid", output: { path: "art-1", dataType: "str" } }]);
});

test("one the nodes below hold already is shown on its node alone", () => {
    const { showResult, calls, shown, outputs } = setUp();
    showResult("grid", made("art-0"), { live: false, handsOn: false });
    expect(shown()).toMatchObject({ code: "success", content: expect.stringContaining("made it") });
    expect(calls.executed).toHaveBeenCalledWith("grid");
    expect(calls.errored).not.toHaveBeenCalled();
    expect(outputs()).toEqual([{ nodeId: "grid", output: { path: "art-0" } }]);
    expect(calls.hydrateRestoredOutputs).not.toHaveBeenCalled();
});
