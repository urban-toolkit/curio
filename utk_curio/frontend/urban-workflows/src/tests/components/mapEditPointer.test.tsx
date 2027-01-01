/**
 * Which Map Editor node says what the work on a map has come to (#662): the
 * points of the line being drawn, with Finish, and why it was refused. Of two
 * nodes that edit one map, it is the one whose work the map shows, and the
 * other goes on as if nothing were drawn. A node that edits two maps says it
 * of the map worked on last, and its Finish ends that map's line alone.
 *
 * The work on each map (`MapEditPointer`) and the rows of the nodes' forms
 * (`DrawnRow`, `MapRefusal`) are the app's, with `mapEditBus` between them.
 * What a node publishes for a map while a line is drawn is given here, as
 * LayerWorkbench publishes it; the whole node is in mapEditsLink.test.tsx.
 */
import React from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";

// The flow brings the maps no selection here.
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => ({ nodes: [] }) }));

import MapEditPointer from "../../components/editFeatures/MapEditPointer";
import { DrawnRow, MapRefusal } from "../../components/editFeatures/workbenchParts";
import { MAP_METRES } from "../../utils/editFeatures/layerCoordinates";
import { publishMapSession, registerEditMap, type MapEditSession } from "../../utils/editFeatures/mapEditBus";

/** The side of each map's canvas, in pixels. */
const SIZE = 400;

/** The map drawn on *canvas*, seen from straight above: a metre to a pixel, from its lower left corner. */
const mapOn = (canvas: HTMLCanvasElement) => ({
  canvas,
  camera: {
    getEye: () => [SIZE / 2, SIZE / 2, 1000],
    getLookAt: () => [SIZE / 2, SIZE / 2, 0],
    getUp: () => [0, 1, 0],
    getViewProjectionMatrix: () => [2 / SIZE, 0, 0, 0, 0, 2 / SIZE, 0, 0, 0, 0, 1, 0, -1, -1, 0, 1],
    getWorldRayDirection: (x: number, y: number) => [SIZE * x - SIZE / 2, SIZE * y - SIZE / 2, -1000],
  },
  layerManager: { layers: [], origin: [0, 0] },
});

/** A map and the work on it, as an Autark node mounts them. */
function MapWork({ mapId }: { mapId: string }) {
  const body = React.useRef<HTMLDivElement>(null);
  const drawnOn = React.useRef<HTMLCanvasElement>(null);
  React.useEffect(() => {
    const canvas = drawnOn.current as HTMLCanvasElement;
    Object.defineProperties(canvas, { offsetWidth: { value: SIZE }, offsetHeight: { value: SIZE } });
    registerEditMap(mapId, mapOn(canvas));
    return () => registerEditMap(mapId, null);
  }, [mapId]);
  return (
    <div ref={body}>
      <canvas ref={drawnOn} data-testid={mapId} />
      <MapEditPointer mapId={mapId} body={body} pane={null} sendSelection={() => {}} />
    </div>
  );
}

/** What the form of the Map Editor node *nodeId* shows of the work on its maps, with its hint. */
function NodeForm({ nodeId }: { nodeId: string }) {
  return (
    <div data-testid={nodeId}>
      <DrawnRow nodeId={nodeId} kind="lines" nouns={{ one: "line", many: "lines" }} />
      <MapRefusal nodeId={nodeId}>
        <span>The hint.</span>
      </MapRefusal>
    </div>
  );
}

/** The work published here, taken back after each test: the map, and the node it is of. */
const published: [string, string][] = [];

/** The node *nodeId* draws lines on *mapId*, each of which *onDrawn* takes or refuses. */
function drawsOn(mapId: string, nodeId: string, onDrawn: MapEditSession["onDrawn"]) {
  published.push([mapId, nodeId]);
  act(() => {
    publishMapSession(mapId, nodeId, {
      interactionId: nodeId,
      active: { table: "streets", label: "Streets", kind: "lines", noun: "line", mode: "draw", features: [], coordinates: MAP_METRES },
      onDrawn,
      onReshape: () => null,
    });
  });
}

/** The work of *nodeId* on *mapId* ends. */
const endsOn = (mapId: string, nodeId: string) => act(() => publishMapSession(mapId, nodeId, null));

/** The pointer pressed on *mapId* at *from* and let go at *to*, in the map's pixels: a drag, or a click where they are one place. */
function press(mapId: string, from: [number, number], to: [number, number]) {
  const event = (type: string, [clientX, clientY]: [number, number], buttons: number) =>
    screen.getByTestId(mapId).dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, buttons, clientX, clientY }));
  act(() => {
    event("pointerdown", from, 1);
    event("pointermove", to, 1);
    event("pointerup", to, 0);
  });
}

/** A click on *mapId* at each of *places*, each the line's next point. */
const clickOn = (mapId: string, ...places: [number, number][]) => places.forEach((place) => press(mapId, place, place));

const form = (nodeId: string) => within(screen.getByTestId(nodeId));
const drawnRow = (nodeId: string) => form(nodeId).queryByTestId("interaction-drawn")?.textContent ?? null;
const finish = (nodeId: string) => form(nodeId).getByTestId("interaction-finish");
const refusal = (nodeId: string) => form(nodeId).queryByTestId("interaction-refusal")?.textContent ?? null;
const hint = (nodeId: string) => form(nodeId).queryByText("The hint.");

afterEach(() => {
  act(() => {
    for (const [mapId, nodeId] of published.splice(0)) publishMapSession(mapId, nodeId, null);
  });
});

test("of two Map Editor nodes on one map, only the one whose work the map shows counts the points and says why its line was refused", () => {
  render(
    <>
      <MapWork mapId="map" />
      <NodeForm nodeId="first" />
      <NodeForm nodeId="second" />
    </>,
  );
  const first = jest.fn(() => null);
  const second = jest.fn(() => "That line is too short.");
  drawsOn("map", "first", first);
  // The map shows the work of the node that published last.
  drawsOn("map", "second", second);
  clickOn("map", [100, 100], [200, 100]);
  expect(drawnRow("second")).toBe("New line · 2 points");
  expect(drawnRow("first")).toBeNull();
  expect(hint("second")).toBeInTheDocument();

  fireEvent.click(finish("second"));
  expect(second).toHaveBeenCalledTimes(1);
  expect(first).not.toHaveBeenCalled();
  expect(refusal("second")).toBe("That line is too short.");
  expect(hint("second")).toBeNull();
  expect(refusal("first")).toBeNull();
  expect(hint("first")).toBeInTheDocument();

  // Its work over, the node says nothing of the map any more.
  endsOn("map", "second");
  expect(drawnRow("second")).toBeNull();
  expect(refusal("second")).toBeNull();
  expect(hint("second")).toBeInTheDocument();
});

test("a Map Editor node on two maps counts the points drawn on the map worked on last, and its Finish ends that map's line alone", () => {
  render(
    <>
      <MapWork mapId="north" />
      <MapWork mapId="south" />
      <NodeForm nodeId="editor" />
    </>,
  );
  const north = jest.fn(() => null);
  const south = jest.fn(() => null);
  drawsOn("north", "editor", north);
  drawsOn("south", "editor", south);
  clickOn("north", [100, 100], [200, 100]);
  expect(drawnRow("editor")).toBe("New line · 2 points");
  // A line begun on the south map is the one the node shows, too short to finish.
  clickOn("south", [50, 300]);
  expect(drawnRow("editor")).toBe("New line · 1 point");
  expect(finish("editor")).toBeDisabled();
  // Back on the north map, its line, with one point more.
  clickOn("north", [300, 100]);
  expect(drawnRow("editor")).toBe("New line · 3 points");
  clickOn("south", [150, 350]);
  expect(drawnRow("editor")).toBe("New line · 2 points");

  fireEvent.click(finish("editor"));
  expect(south.mock.calls).toEqual([[{ type: "LineString", coordinates: [[50, 100], [150, 50]] }, null]]);
  expect(north).not.toHaveBeenCalled();
  // The line on the north map is still being drawn, and the node counts it
  // again, also while the south map, where none is, is dragged.
  expect(drawnRow("editor")).toBe("New line · 3 points");
  press("south", [50, 50], [150, 50]);
  expect(drawnRow("editor")).toBe("New line · 3 points");
  fireEvent.click(finish("editor"));
  expect(north.mock.calls).toEqual([[{ type: "LineString", coordinates: [[100, 300], [200, 300], [300, 300]] }, null]]);
  expect(south).toHaveBeenCalledTimes(1);
  expect(drawnRow("editor")).toBeNull();
});

test("why a line was refused on one map of a Map Editor node goes with a press on its other map", () => {
  render(
    <>
      <MapWork mapId="north" />
      <MapWork mapId="south" />
      <NodeForm nodeId="editor" />
    </>,
  );
  drawsOn("north", "editor", () => "That line is too short.");
  drawsOn("south", "editor", () => null);
  clickOn("north", [100, 100], [200, 100]);
  fireEvent.click(finish("editor"));
  expect(refusal("editor")).toBe("That line is too short.");
  // The line refused keeps its points.
  expect(drawnRow("editor")).toBe("New line · 2 points");

  clickOn("south", [50, 300]);
  expect(refusal("editor")).toBeNull();
  expect(hint("editor")).toBeInTheDocument();
  expect(drawnRow("editor")).toBe("New line · 1 point");
});

test("Enter ends the line drawn on every map of a Map Editor node, and the node says why one was refused, though another was clicked last", () => {
  render(
    <>
      <MapWork mapId="north" />
      <MapWork mapId="south" />
      <NodeForm nodeId="editor" />
    </>,
  );
  const north = jest.fn(() => "That line is too short.");
  const south = jest.fn(() => null);
  drawsOn("north", "editor", north);
  drawsOn("south", "editor", south);
  clickOn("north", [100, 100], [200, 100]);
  clickOn("south", [50, 300], [150, 350]);
  fireEvent.keyDown(document.body, { key: "Enter" });
  expect(north).toHaveBeenCalledTimes(1);
  expect(south).toHaveBeenCalledTimes(1);
  expect(refusal("editor")).toBe("That line is too short.");
  expect(drawnRow("editor")).toBe("New line · 2 points");
});

test("a key pressed in an open menu, such as the node's own, is the menu's, and the line drawn stays", () => {
  render(
    <>
      <MapWork mapId="map" />
      <NodeForm nodeId="editor" />
      <div role="menu">
        <button type="button">Run this node</button>
      </div>
    </>,
  );
  const ends = jest.fn(() => null);
  drawsOn("map", "editor", ends);
  clickOn("map", [100, 100], [200, 100]);
  for (const key of ["Enter", "Escape", "Backspace"]) {
    expect(fireEvent.keyDown(screen.getByRole("button", { name: "Run this node" }), { key })).toBe(true);
  }
  expect(ends).not.toHaveBeenCalled();
  expect(drawnRow("editor")).toBe("New line · 2 points");
});

test("a map that leaves the page takes what its Map Editor node says of it along", () => {
  const page = (withMap: boolean) => (
    <>
      {withMap ? <MapWork mapId="map" /> : null}
      <NodeForm nodeId="editor" />
    </>
  );
  const { rerender } = render(page(true));
  drawsOn("map", "editor", () => "That line is too short.");
  clickOn("map", [100, 100], [200, 100]);
  fireEvent.click(finish("editor"));
  expect(drawnRow("editor")).toBe("New line · 2 points");
  expect(refusal("editor")).toBe("That line is too short.");

  rerender(page(false));
  expect(drawnRow("editor")).toBeNull();
  expect(refusal("editor")).toBeNull();
  expect(hint("editor")).toBeInTheDocument();
});
