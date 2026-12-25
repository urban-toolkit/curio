import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import { faUpload } from "@fortawesome/free-solid-svg-icons";

/**
 * Every drag source of the tool rail's palettes and of the catalog drawers
 * names what it carries: `data-palette` is its palette, the one of its catalog
 * for a drawer's card, and `data-palette-item` its item, the one its own drag
 * writes. An agent's drag of `{palette, item}` starts at the element that names
 * it (`providers/collab/agentDrags.ts`):
 *
 * - a Built-in tile and a package's row carry a node type;
 * - a dataset's row and card, and a layer group's row, the dataset's id;
 * - a model's row and card, the model's package id;
 * - a node package's card, its nodes' types, separated by spaces.
 */

jest.mock("reactflow", () => ({
    useReactFlow: () => ({ getNodes: () => [], setNodes: jest.fn(), setCenter: jest.fn() }),
    useStoreApi: () => ({ getState: () => ({ getNodes: () => [], addSelectedNodes: jest.fn() }) }),
}));
jest.mock("../../providers/ToastProvider", () => ({
    useToastContext: () => ({ showToast: jest.fn() }),
}));
// It pulls in FlowProvider and, through it, vega.
jest.mock("../../components/datasets/catalog/DatasetConnectionBadge", () => ({
    DatasetConnectionBadge: () => null,
}));
jest.mock("../../services/agents/agentsApi", () => ({
    agentsApi: { readDefinition: jest.fn(() => new Promise(() => {})) },
}));

import { AgentPaletteRow } from "../../components/menus/nodes/agentsPalette/AgentPaletteRow";
import { BuiltinPaletteDropdown } from "../../components/menus/nodes/builtinPalette/BuiltinPaletteDropdown";
import { PackageTemplateRow } from "../../components/menus/nodes/toolsMenuPackagePalette/PackagePaletteRows";
import { DatasetGroupRow, DatasetRow } from "../../components/menus/nodes/datasetPalette/DatasetPaletteRows";
import { ModelPaletteRow } from "../../components/menus/nodes/modelsPalette/ModelPaletteRow";
import { DatasetCard } from "../../components/datasets/catalog/DatasetCard";
import { DatasetDetailsContext } from "../../components/datasets/catalog/datasetDetailsContext";
import { PackageCard } from "../../components/packages/publishing/PackageCard";
import type { NodeDescriptor } from "../../registry/types";
import { AGENT_DRAG_MIME, type AgentCard } from "../../services/agents";
import type { DatasetCatalogItem, DatasetPaletteGroup } from "../../services/datasetCatalog";
import type { PackagePayload } from "../../services/packages";
import { ddrnetPackage, template } from "../_support/modelPackages";

/** What a drag of *element* writes, by type, its drag then ended. */
function dragWrites(element: Element | null): Record<string, string> {
    expect(element).not.toBeNull();
    const written: Record<string, string> = {};
    fireEvent.dragStart(element as Element, {
        dataTransfer: {
            setData: (type: string, value: string) => {
                written[type] = value;
            },
            effectAllowed: "",
        },
    });
    fireEvent.dragEnd(element as Element);
    return written;
}

const itemOf = (element: Element | null) => [element?.getAttribute("data-palette"), element?.getAttribute("data-palette-item")];
const dragged = () => document.querySelector('[draggable="true"]');

const dataset = (over: Partial<DatasetCatalogItem> = {}): DatasetCatalogItem =>
    ({
        id: "imported.bikes",
        title: "Bike Routes",
        origin: "imported",
        format: "csv",
        uri: "curio://datasets/imported.bikes",
        consumerNodeIds: [],
        updatedAt: "2026-07-14T00:00:00Z",
        tags: [],
        installed: true,
        ...over,
    }) as DatasetCatalogItem;

const hexbin = {
    id: "acme.shapes/hexbin@1",
    label: "Hexbin",
    description: "",
    icon: faUpload,
    category: "computation",
} as unknown as NodeDescriptor;

const nyc: DatasetPaletteGroup = {
    kind: "group",
    groupId: "osm.nyc",
    title: "NYC",
    members: [
        dataset({ id: "osm.nyc.roads", title: "NYC (roads)", format: "geojson" }),
        dataset({ id: "osm.nyc.parks", title: "NYC (parks)", format: "geojson" }),
    ],
    updatedAt: null,
};

const researcher = {
    id: "agent.curio.researcher",
    version: "1.0.0",
    dirName: "agent.curio.researcher@1",
    name: "Researcher",
    category: "node",
    purpose: "assistant for a node or the canvas",
    capabilities: [],
    hooks: ["node"],
    provenance: { publisher: "curio", trust: "built-in" },
    imported: true,
    published: false,
    requiresAgents: [],
} as unknown as AgentCard;

const shapes = (templates: ReturnType<typeof template>[], dirName = "acme.shapes@1"): PackagePayload =>
    ({
        dirName,
        packageId: dirName.replace(/@\d+$/, ""),
        name: "Shapes",
        version: "1.0.0",
        publisher: "Acme",
        description: "",
        templates,
        lineage: null,
        familyKey: dirName,
    }) as unknown as PackagePayload;

const cardProps = {
    isInstalled: false,
    hasUpdate: false,
    catalogRow: undefined,
    busy: false,
    onInstall: jest.fn(),
    onUpdate: jest.fn(),
};

describe("a rail palette's drag source names its item", () => {
    test("a Built-in tile: its node type, the one its drag writes", () => {
        const dataLoading = {
            id: "curio.builtin/data-loading@1",
            label: "Data Loading",
            category: "data",
            icon: faUpload,
        } as unknown as NodeDescriptor;
        render(<BuiltinPaletteDropdown nodeTypes={[dataLoading]} open setOpen={jest.fn()} />);
        const tile = document.getElementById("tile-data-loading");
        expect(itemOf(tile)).toEqual(["builtin", "curio.builtin/data-loading@1"]);
        expect(dragWrites(tile)["application/reactflow"]).toBe("curio.builtin/data-loading@1");
    });

    test("a package's row: its node type, the one its drag writes", () => {
        render(<PackageTemplateRow desc={hexbin} />);
        const row = document.querySelector('[data-pkg-template-id="acme.shapes/hexbin@1"]');
        expect(itemOf(row)).toEqual(["packages", "acme.shapes/hexbin@1"]);
        expect(dragWrites(row)["application/reactflow"]).toBe("acme.shapes/hexbin@1");
    });

    test("a dataset's row: its dataset's id, the one its drag writes", () => {
        render(
            <DatasetDetailsContext.Provider value={{ openDatasetDetails: jest.fn() }}>
                <DatasetRow dataset={dataset()} />
            </DatasetDetailsContext.Provider>,
        );
        const row = dragged();
        expect(itemOf(row)).toEqual(["datasets", "imported.bikes"]);
        expect(JSON.parse(dragWrites(row)["application/x-curio-dataset"]).datasetId).toBe("imported.bikes");
    });

    test("a layer group's row: the group's id, the one its drag writes", () => {
        render(<DatasetGroupRow group={nyc} />);
        const header = dragged();
        expect(itemOf(header)).toEqual(["datasets", "osm.nyc"]);
        expect(JSON.parse(dragWrites(header)["application/x-curio-dataset"]).datasetId).toBe("osm.nyc");
    });

    test("a model's row: its model's package id, the one its drag writes", () => {
        render(<ModelPaletteRow model={ddrnetPackage()} onOpenDetails={jest.fn()} />);
        const row = dragged();
        expect(itemOf(row)).toEqual(["models", "model.curio.ddrnet23-slim"]);
        expect(JSON.parse(dragWrites(row)["application/x-curio-model"]).modelId).toBe("model.curio.ddrnet23-slim");
    });
});

/**
 * Only the box with the icon used to drag, and a press on the name that moved
 * did nothing. A row is drawn with its icon first, then what it says, then its
 * buttons. What it says selects nodes, or opens the catalog, by a click or a
 * key, but is no `<button>`: Firefox starts no drag from a button's padding.
 */
describe("a row of the four lists drags by any part of it", () => {
    const rows: [string, React.ReactElement, string, string][] = [
        ["a package's", <PackageTemplateRow desc={hexbin} />, "Hexbin", "application/reactflow"],
        ["a dataset's", <DatasetRow dataset={dataset()} />, "Bike Routes", "application/x-curio-dataset"],
        ["a layer group's", <DatasetGroupRow group={nyc} />, "NYC", "application/x-curio-dataset"],
        ["a model's", <ModelPaletteRow model={ddrnetPackage()} onOpenDetails={jest.fn()} />, ddrnetPackage().name, "application/x-curio-model"],
        ["an agent's", <AgentPaletteRow agent={researcher} />, "Researcher", AGENT_DRAG_MIME],
    ];

    test.each(rows)("%s: its icon, its name, and the space around them", (_what, row, name, type) => {
        render(row);
        const whole = dragged() as HTMLElement;
        const said = screen.getByText(name);
        const box = whole.firstElementChild!;
        const written = dragWrites(whole)[type];
        expect(written).toBeTruthy();
        for (const part of [box, box.firstElementChild!, said, said.parentElement!]) {
            expect(part.closest('[draggable="true"]')).toBe(whole);
            expect(part.closest("button")).toBeNull();
            expect(dragWrites(part)[type]).toBe(written);
        }
    });

    test.each(rows)("%s: what it says is still a button, for the mouse and the keyboard", (_what, row, name) => {
        render(row);
        const said = screen.getByText(name).closest('[role="button"]');
        expect(said).toHaveAttribute("tabindex", "0");
    });

    test("an agent's details window, opened from its row, drags no agent", () => {
        render(<AgentPaletteRow agent={researcher} />);
        fireEvent.click(screen.getByRole("button", { name: "View Researcher details" }));
        const inTheWindow = within(screen.getByRole("dialog", { name: "Agent details" })).getAllByText("Researcher")[0];
        expect(dragWrites(inTheWindow)).toEqual({});
    });
});

describe("what a row says, pressed", () => {
    test("a click, Enter and Space each open the agents' catalog; another key and a drag do not", () => {
        const onOpen = jest.fn();
        render(<AgentPaletteRow agent={researcher} onOpen={onOpen} />);
        const said = screen.getByText("Researcher").closest('[role="button"]')!;
        fireEvent.click(said);
        expect(onOpen).toHaveBeenCalledTimes(1);
        fireEvent.keyDown(said, { key: "Enter" });
        expect(onOpen).toHaveBeenCalledTimes(2);
        // Space scrolls the list, unless it is taken.
        expect(fireEvent.keyDown(said, { key: " " })).toBe(false);
        expect(onOpen).toHaveBeenCalledTimes(3);
        expect(fireEvent.keyDown(said, { key: "Tab" })).toBe(true);
        dragWrites(said);
        expect(onOpen).toHaveBeenCalledTimes(3);
    });
});

describe("a catalog drawer's card names its item", () => {
    test("a dataset's card: its dataset's id, the one it shares with the palette's row", () => {
        render(<DatasetCard dataset={dataset()} isInstalled={false} busy={false} onInstall={jest.fn()} />);
        const card = document.querySelector("article");
        expect(itemOf(card)).toEqual(["datasets", "imported.bikes"]);
        expect(card).toHaveAttribute("data-dataset-id", "imported.bikes");
    });

    test("a node package's card: its nodes' types, in the order its drag lists them; none when it has none", () => {
        const pkg = shapes([
            template({ id: "acme.shapes/hexbin@1", label: "Hexbin", paletteOrder: 2 }),
            template({ id: "acme.shapes/heatmap@1", label: "Heatmap", paletteOrder: 1 }),
        ]);
        render(<PackageCard {...cardProps} pkg={pkg} />);
        const card = document.querySelector('article[data-pkg-dir="acme.shapes@1"]');
        expect(card).toHaveAttribute("data-palette", "packages");
        const items = (card!.getAttribute("data-palette-item") ?? "").split(" ");
        expect(items).toEqual(["acme.shapes/heatmap@1", "acme.shapes/hexbin@1"]);
        const written = JSON.parse(dragWrites(card)["application/x-curio-package-card"]);
        expect(items).toEqual(written.nodes.map((node: { nodeType: string }) => node.nodeType));

        // A package with no node drags none, and so names none.
        render(<PackageCard {...cardProps} pkg={shapes([], "acme.empty@1")} />);
        const empty = document.querySelector('article[data-pkg-dir="acme.empty@1"]');
        expect(empty).not.toBeNull();
        expect(empty).not.toHaveAttribute("draggable");
        expect(empty).not.toHaveAttribute("data-palette");
        expect(empty).not.toHaveAttribute("data-palette-item");
    });

    test("a model's card: its model's package id, the one its drag writes", () => {
        render(<PackageCard {...cardProps} pkg={ddrnetPackage()} />);
        const card = document.querySelector('article[data-model-id="model.curio.ddrnet23-slim"]');
        expect(itemOf(card)).toEqual(["models", "model.curio.ddrnet23-slim"]);
        expect(JSON.parse(dragWrites(card)["application/x-curio-model"]).modelId).toBe("model.curio.ddrnet23-slim");
    });
});
