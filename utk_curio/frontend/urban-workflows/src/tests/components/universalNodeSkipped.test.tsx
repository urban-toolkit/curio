/**
 * A node the run did not run, because a node feeding it failed, says so (#603).
 *
 * The runner stops below a failed node and never triggers the nodes after it.
 * Without more, those nodes kept whatever they showed before: a green "Done"
 * and the output of an earlier run, as if they had just run. The runner hands
 * each one the reason instead (`skipExec`, `skipReason`), and the node shows it
 * as its outcome. It is never run for it.
 *
 * A node above it that needs a package only the dataflow's owner has did not
 * fail, so neither did this one (`skipNeedsPackage`): it was not run.
 *
 * Also pinned here: the node's terminal output tells the runner whether it
 * failed, which is what lets the runner stop below a chart or a map as well as
 * below a code node; and a step of a run on the server reaches the node through
 * the same setter (`serverOutput`), a played node's earlier output only while
 * the node still reads running.
 */
import React from "react";
import { act, render } from "@testing-library/react";

const mockSendCode = jest.fn();
const mockSetOutput = jest.fn();
const mockSignalNodeExecDone = jest.fn();
const mockMarkNodeStale = jest.fn();
/** The outcome the node hands its header. */
const mockShown = jest.fn();
/** What the node's behavior gives it: a Data Pool's, the output it shows. */
let mockBehavior: Record<string, unknown> = {};

jest.mock("reactflow", () => ({
  Handle: () => null,
  useEdges: () => [],
  useUpdateNodeInternals: () => () => undefined,
}));
jest.mock("../../components/styles", () => ({
  NodeContainer: ({ children, output }: any) => {
    mockShown(output);
    return <div>{children}</div>;
  },
}));
jest.mock("../../components/editing/NodeEditor", () => {
  const React = require("react");
  return {
    __esModule: true,
    default: ({ setSendCodeCallback }: any) => {
      React.useEffect(() => { setSendCodeCallback(mockSendCode); }, []);
      return null;
    },
  };
});
jest.mock("../../components/DescriptionModal", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/OutputIcon", () => ({ OutputIcon: () => null }));
jest.mock("../../components/edges/InputIcon", () => ({ InputIcon: () => null }));
jest.mock("../../components/UnresolvedNode", () => ({ UnresolvedNode: () => null }));
jest.mock("../../components/agents/attach/NodeAgentBadges", () => ({ NodeAgentBadges: () => null }));
jest.mock("../../components/nodes/NodeOutcomeStrip", () => ({ NodeOutcomeStrip: () => null }));
jest.mock("../../registry/nodeRegistry", () => {
  const descriptor = {
    id: "curio.builtin/python-computation",
    hasCode: true,
    hasGrammar: false,
    hasWidgets: true,
    adapter: {
      handles: [],
      editor: {},
      container: {},
      useNodeBehavior: () => mockBehavior,
    },
  };
  return {
    getNodeDescriptor: () => descriptor,
    tryGetNodeDescriptor: () => descriptor,
    subscribeToRegistry: () => () => {},
  };
});
jest.mock("../../registry/registryReadiness", () => ({
  isRegistryReady: () => true,
  subscribeToRegistryReady: () => () => {},
}));
jest.mock("../../hook/useNodeState", () => {
  const React = require("react");
  return {
    useNodeState: (data: any) => {
      const [sendCode, setSendCode] = React.useState(undefined);
      return {
        output: data.output ?? { code: "", content: "" },
        setOutput: mockSetOutput,
        code: data.code ?? "",
        setCode: () => {},
        sendCode,
        setSendCodeCallback: (fn: any) => setSendCode(() => fn),
        templateData: {},
        user: null,
        promptDescription: () => {},
        closeDescription: () => {},
        showDescriptionModal: false,
      };
    },
  };
});
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    signalNodeExecDone: mockSignalNodeExecDone,
    markNodeStale: mockMarkNodeStale,
    dashboardOn: false,
    edges: [],
    isRunActive: true,
  }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ lockedNodes: {} }),
}));

import UniversalNode from "../../components/UniversalNode";

const PYTHON = "curio.builtin/python-computation";
const REASON = 'No data yet: The node feeding this one, "Load parcels", failed. Open it to see the error.';

function data(extra: Record<string, unknown> = {}) {
  return {
    nodeId: "n1",
    nodeType: PYTHON,
    input: "",
    code: "return input_0['sp_units']",
    // What an earlier, successful run left behind.
    output: { code: "success", content: "Saved to file: old" },
    ...extra,
  };
}

async function mount(nodeData: any) {
  let utils: ReturnType<typeof render>;
  await act(async () => {
    utils = render(<UniversalNode data={nodeData} isConnectable />);
  });
  return utils!;
}

beforeEach(() => {
  jest.clearAllMocks();
  mockBehavior = {};
});

describe("a node the run did not run (#603)", () => {
  test("shows the reason in place of its last output", async () => {
    const utils = await mount(data());
    expect(mockSetOutput).not.toHaveBeenCalled();

    await act(async () => {
      utils.rerender(<UniversalNode data={data({ skipExec: 1, skipReason: REASON })} isConnectable />);
    });

    expect(mockSetOutput).toHaveBeenCalledWith({ code: "error", content: REASON });
  });

  test("is not run for it", async () => {
    const utils = await mount(data());

    await act(async () => {
      utils.rerender(<UniversalNode data={data({ skipExec: 1, skipReason: REASON })} isConnectable />);
    });

    expect(mockSendCode).not.toHaveBeenCalled();
  });
});

describe("a node the run did not run, because a node above it needs a package", () => {
  const NEEDS = '"Depth", the node feeding this one, needs a package. Open it to see which.';
  const LEFT_OUT = { skipExec: 1, skipReason: NEEDS, skipNeedsPackage: true };

  test("says so as no failure, and its last result is out of date", async () => {
    const utils = await mount(data());

    await act(async () => {
      utils.rerender(<UniversalNode data={data(LEFT_OUT)} isConnectable />);
    });

    expect(mockSetOutput.mock.calls).toEqual([[{ code: "not-run", content: NEEDS }]]);
    expect(mockMarkNodeStale).toHaveBeenCalledWith("n1");
    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test("says so over the output a Data Pool owns, until the pool has another", async () => {
    mockBehavior = { outputOverride: { code: "success", content: "its rows" } };
    const utils = await mount(data());

    await act(async () => {
      utils.rerender(<UniversalNode data={data(LEFT_OUT)} isConnectable />);
    });
    expect(mockShown).toHaveBeenLastCalledWith({ code: "not-run", content: NEEDS });

    const others = { code: "success", content: "other rows" };
    mockBehavior = { outputOverride: others };
    await act(async () => {
      utils.rerender(<UniversalNode data={data(LEFT_OUT)} isConnectable />);
    });
    expect(mockShown).toHaveBeenLastCalledWith(others);
  });
});

describe("a node's terminal output tells the runner how it went", () => {
  test("an error reports a failure", async () => {
    await mount(data({ output: { code: "error", content: "RuntimeError: boom" } }));
    expect(mockSignalNodeExecDone).toHaveBeenCalledWith("n1", { failed: true });
  });

  test("a success reports no failure", async () => {
    await mount(data());
    expect(mockSignalNodeExecDone).toHaveBeenCalledWith("n1", { failed: false });
  });
});

describe("a step of a run on the server", () => {
  const BEFORE = { code: "success", content: "Saved to file: old" };

  test("shows on the node through its own setter", async () => {
    const utils = await mount(data());
    const shown = { code: "success", content: "Saved to file: new" };

    await act(async () => {
      utils.rerender(<UniversalNode data={data({ serverOutput: { seq: 1, output: shown } })} isConnectable />);
    });

    expect(mockSetOutput).toHaveBeenCalledWith(shown);
  });

  test("gives a played node its earlier output back while it still reads running", async () => {
    const running = { code: "exec", content: "" };
    const utils = await mount(data({ output: running }));

    await act(async () => {
      utils.rerender(<UniversalNode
        data={data({ output: running, serverOutput: { seq: 1, output: BEFORE, onlyIfRunning: true } })}
        isConnectable
      />);
    });

    expect(mockSetOutput).toHaveBeenCalledWith(BEFORE);
  });

  test("keeps the result a played node's own play showed", async () => {
    const result = { code: "success", content: "Loaded 1 table" };
    const utils = await mount(data({ output: result }));

    await act(async () => {
      utils.rerender(<UniversalNode
        data={data({ output: result, serverOutput: { seq: 1, output: BEFORE, onlyIfRunning: true } })}
        isConnectable
      />);
    });

    expect(mockSetOutput).not.toHaveBeenCalled();
  });
});
