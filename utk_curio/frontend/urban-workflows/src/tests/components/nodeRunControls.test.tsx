/**
 * A node's run controls: Play, which its header starts with, and the word for
 * its last run at the header's right. The same on the canvas and in a notebook
 * cell. Save output is in the node's menu (nodeMenu.test.tsx).
 */
import React from "react";
import { fireEvent, render } from "@testing-library/react";

import { NodeRunControls, type NodeRunControlsProps } from "../../components/nodes/NodeRunControls";

function props(over: Partial<NodeRunControlsProps> = {}): Omit<NodeRunControlsProps, "part"> {
  return {
    disablePlay: false,
    isLoading: false,
    output: { code: "success", content: "" },
    onPlay: jest.fn(),
    ...over,
  };
}

const play = (c: HTMLElement) => c.querySelector("svg.fa-circle-play");

describe("the run controls", () => {
  test("in a node's header: Play alone at the start", () => {
    const p = props();
    const { container } = render(<NodeRunControls {...p} part="play" />);
    expect(play(container)).not.toBeNull();
    expect(container).not.toHaveTextContent("Done");
    fireEvent.click(play(container)!);
    expect(p.onPlay).toHaveBeenCalledTimes(1);
  });

  test("Play uses the kept result, and Shift+click runs the node's code again, as its tooltip says", () => {
    const p = props();
    const { container } = render(<NodeRunControls {...p} part="play" />);
    fireEvent.click(play(container)!);
    expect(p.onPlay).toHaveBeenLastCalledWith(false);

    // Held back, or a Shift+click would select the page's text up to it. The
    // field someone typed in lets go all the same, which writes its value.
    const { getByRole } = render(<input />);
    getByRole("textbox").focus();
    expect(fireEvent.mouseDown(play(container)!, { shiftKey: true })).toBe(false);
    expect(getByRole("textbox")).not.toHaveFocus();
    fireEvent.click(play(container)!, { shiftKey: true });

    expect(p.onPlay).toHaveBeenLastCalledWith(true);
    expect(play(container)!.getAttribute("aria-label")).toMatch(/^Run this node \((Ctrl|Cmd)\+Enter\)$/);
    expect(play(container)!.getAttribute("data-tooltip")).toBe(
      `${play(container)!.getAttribute("aria-label")}. Shift+click runs its code again though nothing changed.`,
    );
  });

  test.each([
    ["Done", "success", false],
    ["Stale", "success", true],
    ["Running", "exec", false],
    ["Error", "error", false],
    // A failure stays one, whatever changed since.
    ["Error", "error", true],
    ["Needs a package", "needs-package", true],
    ["Not run", "not-run", false],
  ])("in a node's header: the status says %s for %s, stale %s, with no second Play", (word, code, stale) => {
    const { container } = render(
      <NodeRunControls {...props({ output: { code, content: "" }, stale })} part="status" />,
    );
    expect(container.textContent).toBe(word);
    expect(play(container)).toBeNull();
  });

  test("a node that never ran says nothing of it", () => {
    for (const output of [undefined, { code: "", content: "" }]) {
      const { container, unmount } = render(<NodeRunControls {...props({ output })} part="status" />);
      expect(container).toBeEmptyDOMElement();
      unmount();
    }
  });

  test("draws a spinner around Play while the node runs, in the same box, and no Play when it has none", () => {
    // Play stays, and takes a press: a map takes one while it draws.
    const p = props({ isLoading: true });
    const running = render(<NodeRunControls {...p} part="play" />);
    expect(running.getByRole("img", { name: "Running" }).parentElement).toBe(play(running.container)!.parentElement);
    fireEvent.click(play(running.container)!);
    expect(p.onPlay).toHaveBeenCalledTimes(1);
    running.unmount();
    const still = render(<NodeRunControls {...props()} part="play" />);
    expect(still.container.querySelector(".curio-node-play > svg.fa-circle-play")).not.toBeNull();
    expect(still.queryByRole("img", { name: "Running" })).toBeNull();
    still.unmount();

    const none = render(<NodeRunControls {...props({ disablePlay: true })} part="play" />);
    expect(none.container).toBeEmptyDOMElement();
  });
});
