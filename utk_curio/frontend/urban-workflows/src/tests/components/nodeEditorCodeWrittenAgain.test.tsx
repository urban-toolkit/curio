/**
 * Code written into a node from outside its editor (`writtenCode`) reaches the
 * editor each time: a new text as the editor's default, and the text the editor
 * was last handed, which its default cannot say again, the way a run's code put
 * back from the Provenance drawer does. Nothing else that changes in the node's
 * data writes into the editor, which can hold typing.
 */
import React from "react";
import { render, screen } from "@testing-library/react";

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ dashboardOn: false }),
}));
jest.mock("@monaco-editor/react", () => ({ __esModule: true, default: () => null }));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ connected: false, users: [], onRemote: jest.fn(() => jest.fn()) }),
}));
jest.mock("../../components/editing/WidgetsEditor", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/editing/CodeEditor", () => ({
  __esModule: true,
  default: ({ defaultValue, restoredCode }: any) => (
    <div
      data-testid="code-editor"
      data-default={defaultValue}
      data-again={restoredCode?.code}
      data-times={restoredCode?.nonce}
    />
  ),
}));

import NodeEditor from "../../components/editing/NodeEditor";
import { writtenCode } from "../../utils/nodeCodeWriters";

const EDITED = "return curio_edit_features(input_0, [{'op': 'remove', 'ids': [2]}])";
const OTHER = "return curio_edit_features(input_0, [])";

/** The node's editor as UniversalNode mounts it: its default is the node's `defaultCode`. */
const editorOf = (data: Record<string, unknown>) => (
  <NodeEditor
    setSendCodeCallback={jest.fn()}
    setOutputCallback={jest.fn()}
    code
    grammar={false}
    widgets={false}
    data={{ nodeId: "n1", outputCallback: jest.fn(), ...data }}
    output={{ code: "", content: "" }}
    nodeType={"curio.builtin/python-computation" as React.ComponentProps<typeof NodeEditor>["nodeType"]}
    readOnly={false}
    defaultValue={data.defaultCode}
  />
);

test("a text written again goes into the editor again, and nothing else in the node's data does", () => {
  const first = writtenCode(EDITED);
  const view = render(editorOf(first));
  const editor = screen.getByTestId("code-editor");
  expect(editor).toHaveAttribute("data-default", EDITED);
  expect(editor).not.toHaveAttribute("data-again");

  // The same edit made again, after its Undo.
  const again = writtenCode(EDITED);
  view.rerender(editorOf(again));
  expect(editor).toHaveAttribute("data-again", EDITED);
  expect(editor).toHaveAttribute("data-times", "1");

  // A new title is no write, nor is the node's data of before.
  view.rerender(editorOf({ ...again, title: "Downtown" }));
  view.rerender(editorOf(first));
  expect(editor).toHaveAttribute("data-times", "1");

  // Another text is the editor's new default, and needs no second way in.
  view.rerender(editorOf(writtenCode(OTHER)));
  expect(editor).toHaveAttribute("data-default", OTHER);
  expect(editor).toHaveAttribute("data-times", "1");

  // An editor that mounts later takes what the node holds, once.
  view.unmount();
  render(editorOf(again));
  expect(screen.getByTestId("code-editor")).not.toHaveAttribute("data-again");
});
