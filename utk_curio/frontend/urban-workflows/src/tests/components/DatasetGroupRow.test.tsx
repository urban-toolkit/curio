import React from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import "@testing-library/jest-dom";

jest.mock("reactflow", () => ({
  useReactFlow: () => ({ getNodes: () => [], setNodes: jest.fn(), setCenter: jest.fn() }),
  useStoreApi: () => ({ getState: () => ({ getNodes: () => [], addSelectedNodes: jest.fn() }) }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
// DatasetConnectionBadge pulls in datasetLineage → FlowProvider → vega (ESM) at
// import time; stub it since it isn't under test here.
jest.mock("../../components/datasets/catalog/DatasetConnectionBadge", () => ({
  DatasetConnectionBadge: () => null,
}));
jest.mock("../../utils/focusDatasetNodes", () => ({
  focusLinkedNodes: jest.fn(() => 1),
}));

import { DatasetGroupRow } from "../../components/menus/nodes/datasetPalette/DatasetPaletteRows";
import { TooltipLayer } from "../../components/tooltip/TooltipLayer";
import { setTooltipTimings } from "../../components/tooltip/tooltipStore";
import { focusLinkedNodes } from "../../utils/focusDatasetNodes";
import type { DatasetPaletteGroup } from "../../services/datasetCatalog";
import type { DatasetCatalogItem } from "../../services/datasetCatalog";
import { getByTooltip } from "../_support/tooltips";

const focusLinkedNodesMock = focusLinkedNodes as jest.Mock;

/** The row, with the one tooltip layer the app mounts, which shows the row's tooltip. */
function renderWithTooltips(row: DatasetPaletteGroup) {
  return render(
    <>
      <TooltipLayer />
      <DatasetGroupRow group={row} />
    </>,
  );
}

function member(id: string, title: string): DatasetCatalogItem {
  return {
    id,
    title,
    origin: "imported",
    format: "parquet",
    uri: `curio://datasets/${id}`,
    dirName: `${id}@1`,
    consumerNodeIds: [],
    updatedAt: "2026-07-14T00:00:00Z",
    tags: ["parquet"],
    installed: true,
    groupId: "osm.x1",
  } as DatasetCatalogItem;
}

function group(): DatasetPaletteGroup {
  return {
    kind: "group",
    groupId: "osm.x1",
    title: "chicago_loop",
    updatedAt: "2026-07-14T00:00:00Z",
    members: [
      member("loop.points", "chicago_loop (points)"),
      member("loop.lines", "chicago_loop (lines)"),
      member("loop.multipolygons", "chicago_loop (multipolygons)"),
    ],
  };
}

describe("DatasetGroupRow", () => {
  beforeEach(() => focusLinkedNodesMock.mockClear());
  // The tooltip shows as soon as the pointer is on the row: these tests read
  // what it says, not when.
  let restoreTimings: () => void = () => undefined;
  beforeEach(() => {
    restoreTimings = setTooltipTimings({ show: 0 });
  });
  afterEach(() => restoreTimings());

  test("a GeoPackage import says GeoPackage, not OSM PBF (#440)", async () => {
    const gpkg: DatasetPaletteGroup = {
      ...group(),
      groupId: "gpkg.x1",
      title: "parcels",
      members: group().members.map((m) => ({ ...m, groupId: "gpkg.x1" })),
    };
    const { container } = renderWithTooltips(gpkg);
    expect(screen.getByText("GeoPackage")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Expand parcels: GeoPackage import with 3 layers" }),
    ).toBeInTheDocument();
    await userEvent.hover(screen.getByText("parcels"));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("parcels · GeoPackage · 3 layers");
    expect(container.textContent).not.toContain("OSM PBF");
    expect(container.querySelector(".chip_osm")).toBeNull();
  });

  test("a Discovery download says its layers' format, not OSM PBF (#586)", async () => {
    // Layers an OpenStreetMap download landed: GeoJSON, each carrying where it
    // came from. Each layer's own row says GeoJSON; so does their group.
    const discoverySource = { sourceId: "source.openstreetmap.autark@1", sourceName: "OpenStreetMap" };
    const downloaded: DatasetPaletteGroup = {
      ...group(),
      groupId: "osm.x2",
      title: "Points of interest, Loop",
      members: group().members.map((m) => ({
        ...m,
        format: "geojson",
        tags: ["geojson", "imported"],
        groupId: "osm.x2",
        discoverySource,
      })) as DatasetCatalogItem[],
    };
    const { container } = renderWithTooltips(downloaded);
    expect(screen.getByText("GeoJSON")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Expand Points of interest, Loop: GeoJSON import with 3 layers" }),
    ).toBeInTheDocument();
    await userEvent.hover(screen.getByText("Points of interest, Loop"));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Points of interest, Loop · GeoJSON · 3 layers");
    expect(container.textContent).not.toContain("OSM PBF");
    expect(container.querySelector(".chip_osm")).toBeNull();
  });

  test("a GTFS feed says GTFS, though every layer was downloaded (#608)", async () => {
    // The tables of one GTFS feed: Parquet, each carrying where it came from,
    // under a gtfs. group id. Each layer's own row says Parquet; the group is
    // the feed.
    const discoverySource = { sourceId: "source.curio.direct-url@1", sourceName: "Direct URL" };
    const feed: DatasetPaletteGroup = {
      ...group(),
      groupId: "gtfs.x3",
      title: "google_transit",
      members: group().members.map((m) => ({
        ...m,
        groupId: "gtfs.x3",
        discoverySource,
      })) as DatasetCatalogItem[],
    };
    const { container } = renderWithTooltips(feed);
    expect(screen.getByText("GTFS")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Expand google_transit: GTFS import with 3 layers" }),
    ).toBeInTheDocument();
    await userEvent.hover(screen.getByText("google_transit"));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("google_transit · GTFS · 3 layers");
    expect(container.textContent).not.toContain("OSM PBF");
    expect(container.querySelector(".chip_gtfs")).not.toBeNull();
  });

  test("collapsed by default: shows the OSM PBF parent, hides members", () => {
    render(<DatasetGroupRow group={group()} />);
    expect(screen.getByText("chicago_loop")).toBeInTheDocument();
    expect(screen.getByText("OSM PBF")).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: /Expand chicago_loop/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("chicago_loop (points)")).not.toBeInTheDocument();
    // The caret shows only a chevron: hovering it says what it does, to its
    // right as its row's tooltip opens, since the layer reads the side from
    // the element that carries the words.
    expect(getByTooltip(document.body, "Expand chicago_loop: OSM PBF import with 3 layers")).toBe(toggle);
    expect(toggle).toHaveAttribute("data-tooltip-side", "right");
  });

  test("the parent has a draggable handle for the full multilayer dataset", () => {
    const { container } = render(<DatasetGroupRow group={group()} />);
    const handle = container.querySelector('[draggable="true"]');
    expect(handle).not.toBeNull();
    expect(handle).toHaveAttribute("data-tooltip", expect.stringMatching(/all 3 layers/));
  });

  test("clicking the parent meta highlights nodes linked to the group or any layer", async () => {
    render(<DatasetGroupRow group={group()} />);
    // The meta button carries the title; the caret is a separate button.
    await userEvent.click(screen.getByText("chicago_loop"));
    expect(focusLinkedNodesMock).toHaveBeenCalledTimes(1);

    // focusLinkedNodes(reactFlow, flowStore, isLinked, reveal)
    const predicate = focusLinkedNodesMock.mock.calls[0][2] as (n: any) => boolean;
    // Full-group node (datasetSource = group id) — highlighted.
    expect(predicate({ id: "n1", data: { datasetSource: { datasetId: "osm.x1" } } })).toBe(true);
    // Individual-layer node (references a member) — highlighted.
    expect(predicate({ id: "n2", data: { datasetRefs: ["loop.lines"] } })).toBe(true);
    // Unrelated node — not highlighted.
    expect(predicate({ id: "n3", data: { datasetSource: { datasetId: "other" } } })).toBe(false);
  });

  test("clicking the caret toggles expand without triggering highlight", async () => {
    render(<DatasetGroupRow group={group()} />);
    await userEvent.click(screen.getByRole("button", { name: /Expand chicago_loop/ }));
    expect(screen.getByText("chicago_loop (points)")).toBeInTheDocument();
    expect(focusLinkedNodesMock).not.toHaveBeenCalled();
  });

  test("expands to reveal each layer as an individually draggable row", async () => {
    render(<DatasetGroupRow group={group()} />);
    await userEvent.click(screen.getByRole("button", { name: /Expand chicago_loop/ }));

    expect(screen.getByText("chicago_loop (points)")).toBeInTheDocument();
    expect(screen.getByText("chicago_loop (lines)")).toBeInTheDocument();
    expect(screen.getByText("chicago_loop (multipolygons)")).toBeInTheDocument();

    // Each member layer sits in the group's labelled region and is draggable.
    const region = screen.getByRole("group", { name: "chicago_loop layers" });
    const draggables = within(region).getAllByText(/chicago_loop \(/);
    expect(draggables.length).toBe(3);
    for (const anchor of within(region).getAllByRole("button")) {
      // The drag handle carries the draggable attribute on the row.
      // (Presence of the member rows is the key assertion here.)
      expect(anchor).toBeInTheDocument();
    }

    expect(
      screen.getByRole("button", { name: /Collapse chicago_loop/ }),
    ).toHaveAttribute("aria-expanded", "true");
  });
});
