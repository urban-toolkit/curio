/**
 * Monaco's editor comes in a file of its own (components/editing/Editor),
 * asked for when a page shows an editor, and a download can be lost. The
 * component that holds a node's editor also runs the node, so neither may wait
 * for that file: the node runs without it, and a later try draws the editor.
 *
 * The file is lost here as a page loses it: what it brings,
 * `@monaco-editor/react`, throws as it is asked for, twice. So nothing the page
 * loads first may ask for it.
 */
import React from "react";
import { act, render, screen } from "@testing-library/react";

/** How often the editor's file was asked for. */
const tries = () => (globalThis as { __editorTries?: number }).__editorTries ?? 0;

jest.mock("@monaco-editor/react", () => {
    const page = globalThis as { __editorTries?: number };
    page.__editorTries = (page.__editorTries ?? 0) + 1;
    if (page.__editorTries <= 2) throw new Error(`Loading chunk monaco failed, try ${page.__editorTries}`);
    const React: typeof import("react") = require("react");
    const Editor = ({ onMount }: any) => {
        const box = React.useRef<HTMLTextAreaElement>(null);
        React.useEffect(() => {
            const editor = {
                getModel: (): null => null,
                getValue: () => box.current!.value,
                setValue: (text: string) => { box.current!.value = text; },
            };
            onMount(editor, {});
        }, []);
        return React.createElement("textarea", { ref: box, "data-testid": "monaco", readOnly: true });
    };
    return { __esModule: true, default: Editor };
});

let mockDashboardOn = false;
jest.mock("../../../providers/FlowProvider", () => ({
    useFlowContext: () => ({
        dashboardOn: mockDashboardOn,
        workflowNameRef: { current: "wf" },
        markNodeExecuted: jest.fn(),
        markNodeStale: jest.fn(),
        markNodeErrored: jest.fn(),
        signalNodeExecDone: jest.fn(),
        playNodesUpTo: jest.fn(),
        isDashboardSource: () => false,
        projectId: null,
        viewerMode: "owner",
        defaultSaveOutputDataset: false,
    }),
}));
jest.mock("../../../providers/ProvenanceProvider", () => ({
    useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../../providers/CollaborationProvider", () => ({
    useCollab: () => ({ connected: false, users: [], lockedNodes: {}, role: null, onRemote: () => () => undefined }),
}));
jest.mock("../../../utils/palettePackageFactoryDraft", () => ({ resolveNodeDisplayLabel: () => "Node" }));
jest.mock("../../../hook/usePackageBackendRun", () => ({ usePackageBackendRun: () => null }));

// The node's component comes with the page. Loaded here, so that a page that
// needs the editor's file for it fails the cases below with what it said.
let loadedNode: React.ComponentType<any> | null = null;
let notLoaded: unknown = null;
try {
    loadedNode = require("../../../components/editing/NodeEditor").default;
} catch (error) {
    notLoaded = error;
}

const PYTHON = "curio.builtin/python-computation";
const CODE = "import pandas as pd\nreturn pd.DataFrame()";

/** A code node on the page, played with `play`, and what each run of it was sent. */
function openNode(data: Record<string, unknown> = {}) {
    if (!loadedNode) throw notLoaded;
    const NodeEditor = loadedNode;
    const interpretCode = jest.fn();
    let send: ((code: string) => void) | undefined;
    const props = {
        setSendCodeCallback: (next: typeof send) => { send = next; },
        setOutputCallback: jest.fn(),
        data: {
            nodeId: "n1",
            nodeType: PYTHON,
            input: "",
            inputTypes: [],
            outputCallback: jest.fn(),
            pythonInterpreter: { interpretCode },
            ...data,
        },
        nodeType: PYTHON,
        readOnly: false,
        code: true,
        grammar: false,
        widgets: false,
        defaultValue: CODE,
    };
    const view = render(<NodeEditor {...props} output={{ code: "", content: "" }} />);
    return {
        container: view.container,
        play: () => {
            view.rerender(<NodeEditor {...props} output={{ code: "exec", content: "" }} />);
            act(() => send!(CODE));
        },
        /** The code of each run, as the interpreter takes it. */
        runs: () => interpretCode.mock.calls.map((sent) => sent[1]),
    };
}

/** Let *ms* pass, with every load that ends meanwhile. */
const pass = (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); });

/** What Monaco's own wrapper draws until its editor is there. */
function wrappersOwnLoading(): HTMLElement {
    const { default: Wrapper, loader } = jest.requireActual("@monaco-editor/react");
    loader.config({ monaco: {} }); // else it downloads Monaco
    const view = render(<Wrapper height="100%" />);
    const box = view.container.querySelector("section")!.cloneNode(true) as HTMLElement;
    view.unmount();
    return box;
}

let said: jest.SpyInstance;
beforeEach(() => {
    mockDashboardOn = false;
    jest.useFakeTimers();
    said = jest.spyOn(console, "error").mockImplementation(() => undefined);
});
afterEach(() => {
    said.mockRestore();
    jest.useRealTimers();
});

// First, while nothing has asked for the file.
test("a dashboard where no tile shows its code never asks for the editor's file, and its nodes run", async () => {
    mockDashboardOn = true;
    const node = openNode({ dashboardPinned: false });
    await pass(60_000);

    expect(tries()).toBe(0);
    expect(node.container.querySelector("section")).toBeNull();

    node.play();
    expect(node.runs()).toEqual([CODE]);
});

test("a node whose editor's file is lost runs, and a later try draws its editor", async () => {
    const node = openNode();
    await pass(0);
    expect(tries()).toBe(1);
    expect(screen.queryByTestId("monaco")).toBeNull();

    // Nothing new to see: the box says what Monaco's own wrapper says.
    const box = node.container.querySelector<HTMLElement>(".curio-node-input section")!;
    const own = wrappersOwnLoading();
    expect(own.textContent).toBe("Loading...");
    expect(box.style.cssText).toBe(own.style.cssText);
    expect(box.firstElementChild!.outerHTML).toBe(own.firstElementChild!.outerHTML);

    // The node is all there, and runs.
    expect(node.container.querySelector("[data-curio-node-output]")).not.toBeNull();
    node.play();
    expect(node.runs()).toEqual([CODE]);

    // The second try, a second later, is lost too; the third, two seconds after it, is not.
    await pass(1_000);
    expect(tries()).toBe(2);
    expect(screen.queryByTestId("monaco")).toBeNull();
    await pass(2_000);
    expect(tries()).toBe(3);
    expect((screen.getByTestId("monaco") as HTMLTextAreaElement).value).toBe(CODE);

    expect(node.runs()).toEqual([CODE]);
    expect(said.mock.calls.map(([line]) => String(line)).filter((line) => line.startsWith("[Editor]"))).toEqual([
        "[Editor] the code editor did not load; trying again in 1 s:",
        "[Editor] the code editor did not load; trying again in 2 s:",
    ]);
});

test("an editor that opens once the file is there is drawn at once", () => {
    openNode();

    expect((screen.getByTestId("monaco") as HTMLTextAreaElement).value).toBe(CODE);
    expect(tries()).toBe(3);
});
