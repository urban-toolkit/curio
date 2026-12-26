import React from "react";
import { render, act } from "@testing-library/react";

// Fake Monaco: uncontrolled model owned by the fake editor; onChange is fired
// by the __type test helper the way real typing would.
jest.mock("@monaco-editor/react", () => {
    // Typed: a jest.mock factory cannot close over the import above, so it
    // re-requires - and an unannotated require() is untyped, which makes
    // React.useRef<any>() a "type arguments on an untyped call" error.
    const React: typeof import("react") = require("react");
    const editors: any[] = [];
    // dev/117: the mount's monaco stub grows setModelMarkers so the credential
    // hint's best-effort markers can be asserted; a test may delete it to
    // exercise the "no markers here" path.
    const setModelMarkers = jest.fn();
    const monacoStub: any = {
        KeyMod: { CtrlCmd: 2048 },
        KeyCode: { Enter: 3 },
        MarkerSeverity: { Warning: 4 },
        editor: { setModelMarkers },
    };
    function makeEditor(initial: string) {
        let value = initial;
        let position = { lineNumber: 1, column: 1 };
        const model = {
            getFullModelRange: () => ({ range: "full" }),
            validatePosition: (p: any) => p,
        };
        const editor: any = {
            getModel: () => model,
            getValue: () => value,
            setValue: (v: string) => { value = v; },
            getPosition: () => position,
            setPosition: (p: any) => { position = p; },
            executeEdits: jest.fn((_s: string, edits: any[]) => {
                value = edits[0].text;
                position = { lineNumber: 9999, column: 9999 };
                return true;
            }),
            pushUndoStop: () => {},
            // What leaving the editor runs, which a test fires (`__blur`).
            __blurs: [] as Array<() => void>,
            onDidBlurEditorText: (handler: () => void) => {
                editor.__blurs.push(handler);
                return { dispose: () => {} };
            },
            __blur: () => editor.__blurs.forEach((handler: () => void) => handler()),
            // Ctrl/Cmd+Enter registers through addAction on mount (#223).
            // Captured so a test can assert the binding, and present at all so
            // the mount does not run against a fake missing half the API.
            __actions: [] as any[],
            addAction(action: any) {
                editor.__actions.push(action);
                return { dispose: () => {} };
            },
            __type(v: string, pos = { lineNumber: 2, column: 3 }) {
                value = v;
                position = pos;
                editor.props?.onChange?.(v, {});
            },
            __position: () => position,
        };
        return editor;
    }
    const MockEditor = (props: any) => {
        const ref = React.useRef<any>(null);
        if (!ref.current) {
            ref.current = makeEditor(props.defaultValue ?? props.value ?? "");
            editors.push(ref.current);
        }
        ref.current.props = props;
        React.useEffect(() => {
            props.onMount?.(ref.current, monacoStub);
        }, []);
        return React.createElement("div", { "data-testid": "mock-monaco" });
    };
    return { __esModule: true, default: MockEditor, __editors: editors, __setModelMarkers: setModelMarkers, __monacoStub: monacoStub };
});

const mockMarkNodeStale = jest.fn();
const mockPlayNodesUpTo = jest.fn();
const mockFlow = { dashboardOn: false };
jest.mock("../../../providers/FlowProvider", () => ({
    useFlowContext: () => ({
        workflowNameRef: { current: "wf" },
        markNodeExecuted: jest.fn(),
        markNodeStale: mockMarkNodeStale,
        playNodesUpTo: mockPlayNodesUpTo,
        signalNodeExecDone: jest.fn(),
        projectId: null,
        defaultSaveOutputDataset: false,
        // What a Play asks of the flow, which a test that plays the node reaches.
        isDashboardSource: () => false,
        dashboardOn: mockFlow.dashboardOn,
    }),
}));
jest.mock("../../../providers/ProvenanceProvider", () => ({
    useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
// In no room, unless a test joins one: `onRemote` keeps each handler, which
// the test fires as the room would.
const mockCollabHandlers: Record<string, (payload: any) => void> = {};
const mockCollabOff = () => ({
    connected: false,
    users: [],
    proposals: [],
    participantId: null,
    role: null,
    lockedNodes: {},
    onRemote: (event: string, handler: (payload: any) => void) => {
        mockCollabHandlers[event] = handler;
        return () => undefined;
    },
    requestCodeChange: jest.fn(),
    approveCodeChange: jest.fn(),
    rejectCodeChange: jest.fn(),
});
let mockCollab: any = mockCollabOff();
jest.mock("../../../providers/CollaborationProvider", () => ({
    useCollab: () => mockCollab,
}));
jest.mock("../../../utils/saveOutputDataset", () => ({
    resolveSaveOutputDataset: () => false,
    shouldSaveOutputOnRun: () => false,
}));
jest.mock("../../../utils/palettePackageFactoryDraft", () => ({
    resolveNodeDisplayLabel: () => "Node",
}));

import CodeEditor from "../../../components/editing/CodeEditor";
import { loadEditor } from "../../../components/editing/Editor";
import { SCROLLBAR_PX } from "../../../components/editing/nodeEditorScrolling";
import { NotebookViewContext } from "../../../providers/flow/notebookViewContext";
import { clearPackageNodes } from "../../../registry/nodeRegistry";
import { forgetNodeFunctions } from "../../../services/packages/nodeFunctions";
import { packagesApi } from "../../../services/packages/packagesApi";
import { clearToken, setToken } from "../../../utils/authApi";
import { registerSavedNode } from "../../_support/savedNode";

// The editor loads on demand (components/editing/Editor): here, before the first case.
beforeAll(loadEditor);

const { __editors, __setModelMarkers, __monacoStub } = jest.requireMock("@monaco-editor/react");
const lastEditor = () => __editors[__editors.length - 1];

const SAVED_CODE = "import pandas as pd\ndf = pd.DataFrame()";

function renderCodeEditor(
    defaultValue: string | undefined,
    opts: { readOnly?: boolean; output?: any; wrapper?: React.ComponentType<any> } = {},
) {
    const sendCodeToWidgets = jest.fn();
    const floatCode = jest.fn();
    const props = (dv: string | undefined) => ({
        setOutputCallback: jest.fn(),
        data: { nodeId: "n1", input: "", inputTypes: [], outputCallback: jest.fn() },
        output: opts.output ?? { code: "", content: "" },
        nodeType: "curio.builtin/python-computation@1" as any,
        replacedCode: "",
        sendCodeToWidgets,
        replacedCodeDirty: 0,
        readOnly: opts.readOnly ?? false,
        defaultValue: dv,
        floatCode,
    });
    const view = render(<CodeEditor {...props(defaultValue)} />, { wrapper: opts.wrapper });
    return {
        sendCodeToWidgets,
        floatCode,
        setDefaultValue: (dv: string | undefined) =>
            view.rerender(<CodeEditor {...props(dv)} />),
        rerenderSame: () => view.rerender(<CodeEditor {...props(defaultValue)} />),
    };
}

describe("the language a node's code is written and runs in", () => {
    afterEach(() => clearPackageNodes());

    /** Plays a node of *nodeType*: its editor's language, and the interpreter its code went to. */
    function played(nodeType: string) {
        const ranOn: string[] = [];
        const interpreter = (language: string) => ({ interpretCode: () => { ranOn.push(language); } });
        const props = (dirty: number): any => ({
            setOutputCallback: jest.fn(),
            data: {
                nodeId: "n1", nodeType, input: "", inputTypes: [], outputCallback: jest.fn(),
                pythonInterpreter: interpreter("python"), jsInterpreter: interpreter("javascript"),
            },
            output: { code: "exec", content: "" },
            nodeType,
            replacedCode: "return 1",
            sendCodeToWidgets: jest.fn(),
            replacedCodeDirty: dirty,
            readOnly: false,
            defaultValue: "return 1",
            floatCode: jest.fn(),
        });
        const view = render(<CodeEditor {...props(0)} />);
        act(() => { view.rerender(<CodeEditor {...props(1)} />); });
        const written = lastEditor().props.language;
        view.unmount();
        return { written, ranOn };
    }

    test("is JavaScript for a JavaScript node, one saved as a package's too, and Python for any other", () => {
        const javascript = { written: "javascript", ranOn: ["javascript"] };
        const python = { written: "python", ranOn: ["python"] };
        expect(played("curio.builtin/js-computation@1")).toEqual(javascript);
        expect(played(registerSavedNode("steps", { engine: "javascript" }))).toEqual(javascript);
        expect(played("curio.builtin/python-computation@1")).toEqual(python);
        expect(played(registerSavedNode("clean", {}))).toEqual(python);
    });
});

describe("CodeEditor content sync (dev/70)", () => {
    beforeEach(() => {
        __editors.length = 0;
        mockMarkNodeStale.mockClear();
    });

    test("loads defaultValue into the editor and resolves widget markers", () => {
        const { sendCodeToWidgets } = renderCodeEditor(SAVED_CODE);
        expect(lastEditor().getValue()).toBe(SAVED_CODE);
        expect(sendCodeToWidgets).toHaveBeenCalledWith(SAVED_CODE);
    });

    test("floats the node's code from the first render, never the editor's empty \"\"", () => {
        // Floated at mount, "" was the node's code until its code came in, and
        // a save taken then kept "" as the node's code.
        const { floatCode } = renderCodeEditor(SAVED_CODE);
        expect(floatCode).toHaveBeenCalledWith(SAVED_CODE);
        expect(floatCode).not.toHaveBeenCalledWith("");
    });

    test("an undefined defaultValue leaves the editor empty (fresh palette node)", () => {
        const { sendCodeToWidgets } = renderCodeEditor(undefined);
        expect(lastEditor().getValue()).toBe("");
        expect(lastEditor().executeEdits).not.toHaveBeenCalled();
        expect(sendCodeToWidgets).not.toHaveBeenCalled();
    });

    test("regression: typing is never rewritten by re-renders with the same defaultValue", () => {
        const { rerenderSame, floatCode } = renderCodeEditor(SAVED_CODE);
        const editor = lastEditor();
        const initialApplies = editor.executeEdits.mock.calls.length;

        act(() => { editor.__type(SAVED_CODE + "\nprint(1)", { lineNumber: 3, column: 9 }); });
        rerenderSame(); // e.g. a context-driven canvas re-render mid-typing
        rerenderSame();

        // No further programmatic writes: content and cursor stay the user's.
        expect(editor.executeEdits.mock.calls.length).toBe(initialApplies);
        expect(editor.getValue()).toBe(SAVED_CODE + "\nprint(1)");
        expect(editor.__position()).toEqual({ lineNumber: 3, column: 9 });
        expect(floatCode).toHaveBeenCalledWith(SAVED_CODE + "\nprint(1)");
    });

    test("regression: defaultValue flipping to undefined and back never clobbers edits", () => {
        const { setDefaultValue } = renderCodeEditor(SAVED_CODE);
        const editor = lastEditor();

        act(() => { editor.__type("user code", { lineNumber: 1, column: 10 }); });
        setDefaultValue(undefined);
        setDefaultValue(SAVED_CODE);

        expect(editor.getValue()).toBe("user code");
    });

    test("a genuinely new external value (dataset drop / LLM apply) replaces content", () => {
        const { setDefaultValue, sendCodeToWidgets } = renderCodeEditor(SAVED_CODE);
        const editor = lastEditor();

        act(() => { editor.__type("user code"); });
        const external = "df = load_dataset('census')";
        setDefaultValue(external);

        expect(editor.getValue()).toBe(external);
        expect(sendCodeToWidgets).toHaveBeenCalledWith(external);
    });

    test("typing marks the node stale", () => {
        renderCodeEditor(SAVED_CODE);
        const editor = lastEditor();
        act(() => { editor.__type("x = 1"); });
        expect(mockMarkNodeStale).toHaveBeenCalledWith("n1");
    });
});


describe("code is typed together, with no vote", () => {
    // ana edits n1 in a room where fabio edits too, and fabio's change to n1
    // is the kind the room used to put to a vote.
    const fabiosChange = {
        id: "prop-1",
        nodeId: "n1",
        kind: "code",
        oldValue: SAVED_CODE,
        newValue: "x = 2",
        proposed_by: { user_id: 8, username: "fabio", participant_id: "p-9" },
        approvals: [],
        rejections: [],
        created_at: 0,
    };

    beforeEach(() => {
        __editors.length = 0;
        for (const key of Object.keys(mockCollabHandlers)) delete mockCollabHandlers[key];
        mockCollab = {
            ...mockCollabOff(),
            connected: true,
            participantId: "p-2",
            role: "owner",
            users: [
                { user_id: 7, username: "ana", participant_id: "p-2", role: "owner" },
                { user_id: 8, username: "fabio", participant_id: "p-9", role: "editor" },
            ],
            proposals: [fabiosChange],
        };
    });
    afterEach(() => {
        mockCollab = mockCollabOff();
    });

    test("leaving the editor after typing proposes nothing", () => {
        renderCodeEditor(SAVED_CODE);
        const editor = lastEditor();
        act(() => { editor.__type("x = 3"); });
        act(() => { editor.__blur(); });
        expect(mockCollab.requestCodeChange).not.toHaveBeenCalled();
    });

    test("no banner asks anyone to approve or reject a change", () => {
        const { screen } = require("@testing-library/react");
        renderCodeEditor(SAVED_CODE);
        expect(screen.queryByText(/proposed a code change/)).toBeNull();
        expect(screen.queryByText(/Awaiting approval/)).toBeNull();
        expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
        expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
    });
});


describe("CodeEditor credential hint (dev/117)", () => {
    const { screen, fireEvent } = require("@testing-library/react");
    const { CREDENTIAL_SCAN_DEBOUNCE_MS } = require("../../../components/editing/CodeEditor");
    const { subscribeApiSettingsRequests } = require("../../../components/apiSettings/apiSettingsRequest");
    const VALUE = "AbCdEf0123456789xyzXYZ-_";
    const KEYED = `import requests\nurl = "https://api.census.gov/data"\napi_key = "${VALUE}"\nreturn 1`;
    const hint = () => screen.queryByTestId("credential-hint");

    beforeEach(() => {
        __editors.length = 0;
        __setModelMarkers.mockClear();
        jest.useFakeTimers();
    });
    afterEach(() => {
        jest.useRealTimers();
    });

    test("typing a key shows the bar after the debounce, naming the line; removing it hides the bar", () => {
        renderCodeEditor(SAVED_CODE);
        const editor = lastEditor();
        act(() => { editor.__type(KEYED); });
        expect(hint()).toBeNull(); // not per keystroke
        act(() => { jest.advanceTimersByTime(CREDENTIAL_SCAN_DEBOUNCE_MS); });
        expect(hint()).toHaveTextContent("Line 3 looks like an API key.");
        expect(hint()).toHaveTextContent('curio_secret("<name>")');
        expect(hint()!.textContent).not.toContain(VALUE);
        act(() => { editor.__type(KEYED.replace(`api_key = "${VALUE}"`, 'api_key = curio_secret("census")')); });
        act(() => { jest.advanceTimersByTime(CREDENTIAL_SCAN_DEBOUNCE_MS); });
        expect(hint()).toBeNull();
    });

    test("content that arrives whole is scanned at once, and the markers follow the findings", () => {
        const { setDefaultValue } = renderCodeEditor(SAVED_CODE);
        expect(hint()).toBeNull();
        act(() => { setDefaultValue(KEYED); }); // an external apply — no debounce
        expect(hint()).toHaveTextContent("Line 3 looks like an API key.");
        const [, owner, markers] = __setModelMarkers.mock.calls[__setModelMarkers.mock.calls.length - 1];
        expect(owner).toBe("curio-credential");
        expect(markers).toEqual([expect.objectContaining({ severity: 4, startLineNumber: 3, endLineNumber: 3 })]);
        expect(JSON.stringify(markers)).not.toContain(VALUE);
        act(() => { lastEditor().__type("return 1"); jest.advanceTimersByTime(CREDENTIAL_SCAN_DEBOUNCE_MS); });
        expect(hint()).toBeNull();
        expect(__setModelMarkers.mock.calls[__setModelMarkers.mock.calls.length - 1][2]).toEqual([]);
    });

    test("Dismiss hides the bar for that finding; a different literal shows it again", () => {
        const { setDefaultValue } = renderCodeEditor(KEYED);
        expect(hint()).not.toBeNull();
        fireEvent.click(screen.getByRole("button", { name: "Dismiss this hint" }));
        expect(hint()).toBeNull();
        act(() => { setDefaultValue(KEYED + `\ntoken = "${VALUE}"`); });
        expect(hint()).toHaveTextContent("Lines 3 and 5 look like API keys.");
    });

    test("Save as API key asks for the settings form with the code's host and a suggested name", () => {
        const seen: unknown[] = [];
        const off = subscribeApiSettingsRequests((f: unknown) => seen.push(f));
        renderCodeEditor(KEYED);
        fireEvent.click(screen.getByRole("button", { name: "Save this key in API Settings" }));
        expect(seen).toEqual([{ section: "connection-keys", host: "api.census.gov", suggestedName: "census" }]);
        off();
    });

    test("a read-only editor shows the text alone", () => {
        renderCodeEditor(KEYED, { readOnly: true });
        expect(hint()).toHaveTextContent("Line 3 looks like an API key.");
        expect(screen.queryByRole("button", { name: "Save this key in API Settings" })).toBeNull();
        expect(screen.queryByRole("button", { name: "Dismiss this hint" })).toBeNull();
    });

    test("a Monaco without setModelMarkers still gets the bar", () => {
        const saved = __monacoStub.editor;
        delete __monacoStub.editor;
        try {
            renderCodeEditor(KEYED);
            expect(hint()).toHaveTextContent("Line 3 looks like an API key.");
            expect(__setModelMarkers).not.toHaveBeenCalled();
        } finally {
            __monacoStub.editor = saved;
        }
    });

    test("the bar is a polite status region and never blocks: the model keeps the typed code", () => {
        renderCodeEditor(KEYED);
        expect(hint()).toHaveAttribute("role", "status");
        expect(hint()).toHaveAttribute("aria-live", "polite");
        expect(lastEditor().getValue()).toBe(KEYED);
    });
});

/**
 * #354: the editor half of Ctrl/Cmd+Enter was registered on mount and nothing
 * ever checked it. The fake above has recorded ``__actions`` since #223 with a
 * comment saying "so a test can assert the binding" - and no test read it.
 */
describe("the run-node shortcut is bound to the editor (#223)", () => {
    test("registers the action on mount", () => {
        renderCodeEditor(SAVED_CODE);
        const action = lastEditor().__actions.find((a: any) => a.id === "curio.runNode");
        expect(action).toBeDefined();
        expect(action.label).toBe("Run this node");
    });

    test("binds it to Ctrl/Cmd+Enter", () => {
        // CtrlCmd | Enter, from the KeyMod/KeyCode values the fake supplies on
        // mount. A keybinding that drifts off this chord is the regression.
        renderCodeEditor(SAVED_CODE);
        const action = lastEditor().__actions.find((a: any) => a.id === "curio.runNode");
        expect(action.keybindings).toEqual([2048 | 3]);
    });

    test("running it plays this node", () => {
        renderCodeEditor(SAVED_CODE);
        const action = lastEditor().__actions.find((a: any) => a.id === "curio.runNode");
        act(() => { action.run(); });
        expect(mockPlayNodesUpTo).toHaveBeenCalledWith("n1");
    });
});

describe("CodeEditor's look", () => {
    const wrapper = () => document.querySelector("[data-testid=\"mock-monaco\"]")!.parentElement as HTMLElement;
    const outputBox = () => document.querySelector("[data-curio-node-output]") as HTMLElement;

    afterEach(() => { mockFlow.dashboardOn = false; });

    test("on the canvas, the code sits in a plain gray box with no line numbers, gutter or ruler, over an output with no rule or fill", () => {
        renderCodeEditor(SAVED_CODE);
        expect(wrapper()).toHaveClass("curio-node-input");
        expect(lastEditor().props.options).toMatchObject({
            lineNumbers: "off",
            glyphMargin: false,
            folding: false,
            renderLineHighlight: "none",
            overviewRulerLanes: 0,
        });
        expect(outputBox().style.backgroundColor).toBe("rgb(255, 255, 255)");
        expect(outputBox().style.borderTop).not.toContain("solid");
    });

    test("on a dashboard tile, keeps Monaco's own look and the output's gray box under a rule", () => {
        mockFlow.dashboardOn = true;
        renderCodeEditor(SAVED_CODE);
        expect(wrapper()).not.toHaveClass("curio-node-input");
        expect(lastEditor().props.options.lineNumbers).toBeUndefined();
        expect(outputBox().style.backgroundColor).toBe("rgb(247, 247, 247)");
        expect(outputBox().style.borderTop).toContain("solid");
    });

    // Which package a node needs, said under its last result, and how to get it.
    const DONE = { code: "success", content: "Saved to file: depth-1" };
    const NEEDS = {
        code: "needs-package",
        content: "Saved to file: depth-1",
        missingModule: {
            module: "", distribution: null, installable: false, reason: "package-needed", detail: null,
            package: { id: "ai.test.flood-tools", kind: "node", name: "Flood tools" }, why: "changed", from: "owner",
        },
    };
    type Wrapper = React.FC<{ children?: React.ReactNode }>;
    const InACell: Wrapper = ({ children }) => (
        <NotebookViewContext.Provider value={{ on: true, laneX: new Map(), cellWidth: 900, reveal: () => true }}>
            {children}
        </NotebookViewContext.Provider>
    );

    test("on the canvas, the output of a node that needs a package is as tall as its words, up to 60% of the node's body", () => {
        renderCodeEditor(SAVED_CODE, { output: NEEDS });
        expect(outputBox()).toHaveTextContent("It needs Flood tools");
        expect(outputBox().style.maxHeight).toBe("60%");
    });

    test.each<[string, object, boolean, Wrapper | undefined, string]>([
        ["any other output on the canvas", DONE, false, undefined, ""],
        ["such an output on a dashboard tile", NEEDS, true, undefined, ""],
        ["such an output in a notebook cell", NEEDS, false, InACell, "320px"],
    ])("guard: %s keeps the height it had", (_which, output, dashboardOn, wrapper, height) => {
        mockFlow.dashboardOn = dashboardOn;
        renderCodeEditor(SAVED_CODE, { output, wrapper });
        expect(outputBox().style.maxHeight).toBe(height);
    });
});

describe("a running node's output says what its run does", () => {
    const outputBox = () => document.querySelector("[data-curio-node-output]") as HTMLElement;
    const props = (output: { code: string; content: string }) => ({
        setOutputCallback: jest.fn(),
        data: { nodeId: "n1", input: "", inputTypes: [], outputCallback: jest.fn() },
        output,
        nodeType: "curio.builtin/python-computation@1" as any,
        replacedCode: "",
        sendCodeToWidgets: jest.fn(),
        replacedCodeDirty: 0,
        readOnly: false,
        defaultValue: SAVED_CODE,
        floatCode: jest.fn(),
    });

    beforeEach(() => {
        __editors.length = 0;
    });

    test("Running..., or what its run says it is doing, such as how far its weights have downloaded", () => {
        const view = render(<CodeEditor {...props({ code: "exec", content: "" })} />);
        expect(outputBox().textContent).toBe("[*]:Running...");

        const message = "Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)";
        view.rerender(<CodeEditor {...props({ code: "exec", content: message })} />);
        expect(outputBox().textContent).toBe(`[*]:${message}`);

        view.rerender(<CodeEditor {...props({ code: "exec", content: "" })} />);
        expect(outputBox().textContent).toBe("[*]:Running...");
    });

    test("a Play the browser runs, as a hosted guest's does, shows how far its downloads have come while it waits", () => {
        const interpretCode = jest.fn();
        const setOutputCallback = jest.fn();
        const played = (dirty: number) => {
            const base = props({ code: "exec", content: "" });
            return (
                <CodeEditor
                    {...base}
                    data={{ ...base.data, pythonInterpreter: { interpretCode } }}
                    setOutputCallback={setOutputCallback}
                    replacedCode="return 1"
                    replacedCodeDirty={dirty}
                />
            );
        };
        const view = render(played(0));
        view.rerender(played(1));

        expect(interpretCode).toHaveBeenCalledTimes(1);
        // What the Play hands its run to say how far the node's downloads have come.
        const onProgress = interpretCode.mock.calls[0][13];
        expect(typeof onProgress).toBe("function");
        const message = "Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)";
        act(() => { onProgress(message); });
        expect(setOutputCallback).toHaveBeenLastCalledWith({ code: "exec", content: message });
        // The downloads over, the node runs.
        act(() => { onProgress(""); });
        expect(setOutputCallback).toHaveBeenLastCalledWith({ code: "exec", content: "" });
    });
});

/**
 * The header's Functions are read where a node's code is edited. The
 * dashboard page mounts every node of the dataflow and asks the server for
 * nothing but its own runs, so a code editor there reads no list, even in a
 * browser that holds a session.
 */
describe("what a node's code can call is read on the canvas, never on a dashboard", () => {
    let nodeFunctions: jest.SpyInstance;

    beforeEach(() => {
        setToken("a-session-token");
        // The lists are kept per page: each test starts with none read.
        forgetNodeFunctions();
        nodeFunctions = jest.spyOn(packagesApi, "nodeFunctions").mockResolvedValue({ engine: "python", curio: [], modules: [] });
    });
    afterEach(() => {
        nodeFunctions.mockRestore();
        clearToken();
        mockFlow.dashboardOn = false;
    });

    /** Lets a read the editor asked for reach the API and come back. */
    const settle = () => act(async () => {
        for (let i = 0; i < 10; i += 1) await Promise.resolve();
    });

    test("on the canvas, with a session, the editor reads its node's list", async () => {
        renderCodeEditor(SAVED_CODE);
        await settle();
        expect(nodeFunctions.mock.calls.map(([nodeType]) => nodeType)).toEqual(["curio.builtin/python-computation@1"]);
    });

    test("on a dashboard tile, with a session, it reads nothing and a capture has nothing to wait for", async () => {
        mockFlow.dashboardOn = true;
        renderCodeEditor(SAVED_CODE);
        await settle();
        expect(nodeFunctions).not.toHaveBeenCalled();
        expect(document.querySelector("[data-curio-functions]")!.getAttribute("data-curio-functions")).toBe("ready");
    });
});

/**
 * #1004: the code scrolls as a Jupyter cell's does. It is never wrapped and no
 * line break is added, so a long line scrolls sideways, and each bar shows at
 * rest whenever the code runs past its side: the thin scrollbar of Curio's
 * panels, whose class the editor carries (thinScrollbar.test.ts reads its
 * rules). Monaco shows a "visible" bar only when its side overflows
 * (test_code_editor_scrollbar_e2e.py).
 */
describe("CodeEditor's scrolling", () => {
    afterEach(() => { mockFlow.dashboardOn = false; });

    test.each([
        ["on the canvas", false],
        ["on a dashboard tile", true],
    ])("%s, never wraps the code and shows each bar at rest where it overflows, in the shared 6 px bar", (_where, dashboardOn) => {
        mockFlow.dashboardOn = dashboardOn;
        renderCodeEditor(SAVED_CODE);
        expect(lastEditor().props.options).toMatchObject({
            wordWrap: "off",
            extraEditorClassName: "thinScrollbar",
            scrollbar: {
                vertical: "visible",
                horizontal: "visible",
                verticalScrollbarSize: SCROLLBAR_PX,
                horizontalScrollbarSize: SCROLLBAR_PX,
                // A wheel the editor cannot use still goes on to the page.
                alwaysConsumeMouseWheel: false,
            },
        });
    });
});

/**
 * #742: every code editor that mounted wrapped `window.ResizeObserver` again,
 * so an observer made after N editors ran its callback N animation frames
 * after the resize: a chart's refit or a map's resize, later with every code
 * node in the session.
 */
describe("code editors defer ResizeObserver callbacks by one frame, however many mount (#742)", () => {
    // jsdom has no ResizeObserver: this one records each callback it is given,
    // so a test can deliver a resize the way the browser does.
    class FakeResizeObserver {
        static made: FakeResizeObserver[] = [];
        constructor(public callback: ResizeObserverCallback) { FakeResizeObserver.made.push(this); }
        observe() {}
        unobserve() {}
        disconnect() {}
    }
    let frames: FrameRequestCallback[] = [];
    const runOneFrame = () => act(() => {
        const due = frames;
        frames = [];
        due.forEach((callback) => callback(0));
    });
    let savedObserver: any;
    let savedFrame: any;

    beforeEach(() => {
        savedObserver = (window as any).ResizeObserver;
        savedFrame = window.requestAnimationFrame;
        (window as any).ResizeObserver = FakeResizeObserver;
        FakeResizeObserver.made = [];
        frames = [];
        window.requestAnimationFrame = (callback: FrameRequestCallback) => frames.push(callback);
    });
    afterEach(() => {
        (window as any).ResizeObserver = savedObserver;
        window.requestAnimationFrame = savedFrame;
    });

    test("the first editor wraps it, and the ones after leave that wrapper in place", () => {
        renderCodeEditor("a = 1");
        const wrapped = window.ResizeObserver;
        expect(wrapped).not.toBe(FakeResizeObserver);
        renderCodeEditor("b = 2");
        renderCodeEditor("c = 3");
        expect(window.ResizeObserver).toBe(wrapped);
    });

    test("an observer made after three editors mounted runs one frame after a resize", () => {
        renderCodeEditor("a = 1");
        renderCodeEditor("b = 2");
        renderCodeEditor("c = 3");
        const seen = jest.fn();
        new window.ResizeObserver(seen);
        const browserSide = FakeResizeObserver.made[FakeResizeObserver.made.length - 1];

        browserSide.callback([], browserSide as any);
        expect(seen).not.toHaveBeenCalled();
        runOneFrame();
        expect(seen).toHaveBeenCalledTimes(1);
    });
});
