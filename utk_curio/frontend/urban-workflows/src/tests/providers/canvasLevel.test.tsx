/**
 * Whether the canvas is zoomed out so far that its nodes show a summary
 * (`providers/flow/canvasLevel`): under 50%, one answer for the whole canvas,
 * which a wheel or a pinch has to pass by a margin and a fit does not. The zoom
 * reaches only what keeps one size on screen, and a step of it renders nothing.
 */
import React, { useRef } from "react";
import { act, render } from "@testing-library/react";
import "@testing-library/jest-dom";

type FlowState = { transform: [number, number, number]; domNode: HTMLElement | null };
type Listener = (state: FlowState, before: FlowState) => void;
/** React Flow's store, as far as the level reads it. */
const mockStore = {
  state: { transform: [0, 0, 1], domNode: null } as FlowState,
  listeners: new Set<Listener>(),
  getState(): FlowState {
    return this.state;
  },
  subscribe(listener: Listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  },
  set(change: Partial<FlowState>) {
    const before = this.state;
    this.state = { ...before, ...change };
    this.listeners.forEach((listener) => listener(this.state, before));
  },
};
jest.mock("reactflow", () => ({ useStoreApi: () => mockStore }));

import {
  CanvasLevelContext, FAR_ATTR, SIZE_SETTLE_MS, createCanvasLevel, farAt, useFar, useFollowedLevel, useSized,
} from "../../providers/flow/canvasLevel";

describe("the line", () => {
  test.each([
    // zoom, showed summaries, by hand, shows them
    ["a fit just under it", 0.499, false, false, true],
    ["a fit on it", 0.5, false, false, false],
    ["a fit on it that came back a hair under", 0.49999, true, false, false],
    ["a fit just over it", 0.501, true, false, false],
    ["a wheel that rests just under it", 0.49, false, true, false],
    ["a wheel well under it", 0.47, false, true, true],
    ["a wheel that rests just over it", 0.51, true, true, true],
    ["a wheel well over it", 0.53, true, true, false],
  ])("%s", (_what, zoom, was, byHand, far) => {
    expect(farAt(zoom, was, byHand)).toBe(far);
  });
});

test("only a change of the answer is told", () => {
  const level = createCanvasLevel();
  const told = jest.fn();
  const stop = level.subscribe(told);
  for (const zoom of [0.9, 0.6, 0.5]) level.moved(zoom, true);
  expect([told.mock.calls.length, level.far()]).toEqual([0, false]);
  for (const zoom of [0.4, 0.3, 0.2]) level.moved(zoom, true);
  expect([told.mock.calls.length, level.far()]).toEqual([1, true]);
  stop();
  level.moved(1, false);
  expect([told.mock.calls.length, level.far()]).toEqual([1, false]);
});

describe("on a canvas", () => {
  let move: (zoom: number, event?: Event | null) => void;
  const renders = { far: 0, other: 0 };

  function Sized() {
    const ref = useRef<HTMLDivElement>(null);
    useSized(ref);
    return <div ref={ref} data-testid="sized" />;
  }
  function Listens() {
    renders.far += 1;
    return <span data-testid="far">{String(useFar())}</span>;
  }
  const Other = React.memo(function Other() {
    renders.other += 1;
    return null;
  });
  const also = jest.fn();
  function Canvas() {
    const { level, onMove } = useFollowedLevel(also);
    // React Flow's own order: its store changes, then the call.
    move = (zoom, event = null) => {
      mockStore.set({ transform: [0, 0, zoom] });
      onMove(event as MouseEvent | null, { x: 0, y: 0, zoom });
    };
    return (
      <CanvasLevelContext.Provider value={level}>
        <Sized />
        <Listens />
        <Other />
      </CanvasLevelContext.Provider>
    );
  }

  beforeEach(() => {
    mockStore.listeners.clear();
    mockStore.state = { transform: [0, 0, 1], domNode: null };
    Object.assign(renders, { far: 0, other: 0 });
    also.mockClear();
  });

  test("whatever else follows the canvas's moves is told of each, with its event", () => {
    render(<Canvas />);
    const wheel = new Event("wheel");
    act(() => move(0.8, wheel));
    act(() => move(0.3));
    expect(also.mock.calls).toEqual([
      [wheel, { x: 0, y: 0, zoom: 0.8 }],
      [null, { x: 0, y: 0, zoom: 0.3 }],
    ]);
  });

  test("React Flow's element is marked, once it is there, and what listens is told", () => {
    const { getByTestId } = render(<Canvas />);
    act(() => move(0.2));
    expect(getByTestId("far")).toHaveTextContent("true");
    const flow = document.createElement("div");
    act(() => mockStore.set({ domNode: flow }));
    expect(flow).toHaveAttribute(FAR_ATTR);
    act(() => move(1));
    expect(flow).not.toHaveAttribute(FAR_ATTR);
    expect(getByTestId("far")).toHaveTextContent("false");
  });

  test("a canvas that opens zoomed out shows summaries at once", () => {
    mockStore.state = { transform: [0, 0, 0.16], domNode: document.createElement("div") };
    const { getByTestId } = render(<Canvas />);
    expect(getByTestId("far")).toHaveTextContent("true");
    expect(getByTestId("sized").style.getPropertyValue("--curio-zoom")).toBe("0.16");
    expect(mockStore.state.domNode).toHaveAttribute(FAR_ATTR);
  });

  test("a step of a zoom renders nothing, and what keeps its size follows by a quarter, then exactly", () => {
    jest.useFakeTimers();
    try {
      const { getByTestId } = render(<Canvas />);
      const size = () => getByTestId("sized").style.getPropertyValue("--curio-zoom");
      const step = (zoom: number) => {
        act(() => move(zoom, new Event("wheel")));
        return size();
      };
      expect(step(0.4)).toBe("0.4");
      const before = { ...renders };
      expect([0.36, 0.33, 0.31, 0.27].map(step)).toEqual(["0.4", "0.4", "0.31", "0.31"]);
      act(() => void jest.advanceTimersByTime(SIZE_SETTLE_MS));
      expect(size()).toBe("0.27");
      expect(renders).toEqual(before);
      expect(renders.other).toBe(1);
    } finally {
      jest.useRealTimers();
    }
  });

  test("a gesture that ends moves the line for no fit after it, as a plain press on the canvas would with a flag", () => {
    const { getByTestId } = render(<Canvas />);
    act(() => move(0.49, new Event("wheel")));
    expect(getByTestId("far")).toHaveTextContent("false");
    act(() => move(0.49));
    expect(getByTestId("far")).toHaveTextContent("true");
  });
});

test("where nothing follows a view, as on a dashboard, nodes are whole", () => {
  function Far() {
    return <>{String(useFar())}</>;
  }
  expect(render(<Far />).container).toHaveTextContent("false");
});
