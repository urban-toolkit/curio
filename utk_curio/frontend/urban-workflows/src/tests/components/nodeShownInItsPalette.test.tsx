import React, { useState } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom";

import type { NodeDescriptor } from "../../registry/types";
import { ddrnetPackage } from "../_support/modelPackages";

/**
 * "Show in Node Catalog", in a node's menu, shows where the node comes from:
 * the tool rail opens the palette that lists it, scrolls to its row, its
 * package's section open, and marks it. The row says Built-in nodes or Model
 * Catalog for a node of those, and is left out where no palette lists the node.
 * The WAITING pill of a node whose package waits for the dataflow's owner shows
 * the same row. The menu, the rail and its Built-in, Node Catalog and Model
 * Catalog palettes are the real ones.
 */

function mockNode(type: string, pkg: Record<string, unknown> = {}) {
    const [packageId, templateId] = type.replace(/@1$/, "").split("/");
    return {
        id: type,
        label: templateId,
        category: "computation",
        description: "",
        source: "package",
        icon: require("@fortawesome/free-solid-svg-icons").faTree,
        package: { packageId, major: 1, version: "1.0.0", name: packageId, ...pkg },
    };
}
const mockForkOfCharts = {
    lineage: { forkedFrom: { packageId: "acme.charts", major: 1 }, root: { packageId: "acme.charts", major: 1 } },
};
const mockTypes = [
    mockNode("curio.builtin/data-loading@1"),
    mockNode("acme.maps/heat@1"),
    mockNode("acme.charts/bars@1"),
    mockNode("acme.charts/donuts@1"),
    mockNode("acme.charts-north/donuts@1", mockForkOfCharts),
    mockNode("acme.charts-south/donuts@1", mockForkOfCharts),
    mockNode("model.curio.ddrnet23-slim/image-segmentation@1", { kind: "model" }),
];

jest.mock("reactflow", () => ({
    useReactFlow: () => ({ getNodes: () => [], setNodes: jest.fn(), setCenter: jest.fn() }),
    useStoreApi: () => ({ getState: () => ({ getNodes: () => [], addSelectedNodes: jest.fn() }) }),
}));
jest.mock("../../components/menus/nodes/datasetPalette", () => ({ DatasetsPaletteDropdown: () => null }));
jest.mock("../../components/menus/nodes/agentsPalette", () => ({ AgentsPaletteDropdown: () => null }));
jest.mock("../../components/packages/editing", () => ({ PackageMetadataModal: () => null }));
/** The types the palettes list: this dataflow's. */
let mockListed = mockTypes;
jest.mock("../../registry", () => ({
    getPaletteNodeTypes: () => mockListed,
    subscribeToRegistry: () => () => {},
}));
jest.mock("../../registry/nodeRegistry", () => ({
    getPaletteNodeTypes: () => mockListed,
    subscribeToRegistry: () => () => {},
    tryGetNodeDescriptor: (id: string) => mockTypes.find((one) => one.id === id),
}));
jest.mock("../../registry/registryReadiness", () => ({
    isRegistryReady: () => true,
    subscribeToRegistryReady: () => () => {},
}));
jest.mock("../../registry/packagesClient", () => ({ BUILTIN_PACKAGE_ID: "curio.builtin" }));
jest.mock("../../registry/packageRegistryBootstrap", () => ({ refreshPackageRegistry: jest.fn() }));
jest.mock("../../services/packages/packagesApi", () => {
    const lists = async () => ({
        packages: [require("../_support/modelPackages").ddrnetPackage()], families: [], catalogCollisions: [],
    });
    return {
        packagesApi: {
            catalog: lists,
            listInstalled: lists,
            factoryCapabilities: async () => ({ catalogPublish: true }),
            getDefaults: async () => ({ packages: [] }),
        },
    };
});
jest.mock("../../providers/FlowProvider", () => ({
    useFlowContext: () => ({ runAllNodes: jest.fn(), packages: ["model.curio.ddrnet23-slim@1"] }),
}));
jest.mock("../../providers/UserProvider", () => ({ useUserContext: () => ({ user: { id: 1 } }) }));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
jest.mock("../../providers/packages/NodeCatalogDrawerProvider", () => ({
    useNodeCatalogDrawer: () => ({ openNodeCatalogDrawer: jest.fn() }),
}));
jest.mock("../../providers/modelCatalog", () => ({
    useModelCatalogDrawer: () => ({ openModelCatalogDrawer: jest.fn() }),
}));

import ToolsMenu from "../../components/menus/nodes/ToolsMenu";
import { NodeMenu } from "../../components/nodes/NodeMenu";
import { PackageMetaHeader } from "../../components/packages/editing/PackageMetaHeader";
import { NotebookViewContext } from "../../providers/flow/notebookViewContext";
import { PackagePaletteProvider } from "../../providers/packages/PackagePaletteContext";
import type { EditorRequest } from "../../services/editorRequests";

/** Every element the page was scrolled to, in order. */
let scrolledTo: Element[] = [];

beforeEach(() => {
    scrolledTo = [];
    mockListed = mockTypes;
    sessionStorage.clear();
    Element.prototype.scrollIntoView = function () {
        scrolledTo.push(this);
    };
});

/** What the menu asks of the node itself, none of it here. */
const NOTHING_ELSE = {
    type: "Type", run: false, running: false, rename: false, settings: false, about: false, provenance: false,
    savesOutput: null, pinned: false, tabs: [], fold: null, delete: false,
};
const REQUEST = {
    proposalId: "r1", kind: "packages", tool: "package.install", status: "pending", summary: "", preview: "",
    by: { kind: "person", account: "bob", name: "Bob Test" }, nodeIds: [], dirName: "acme.charts@1", packageName: "Charts",
} as unknown as EditorRequest;

/** A node of *type* with its menu, or, *waiting*, its WAITING pill, beside the tool rail. */
function Canvas({ type, rail = true, waiting = false }: { type: string; rail?: boolean; waiting?: boolean }) {
    const node = mockTypes.find((one) => one.id === type) as unknown as NodeDescriptor;
    const [card, setCard] = useState<HTMLElement | null>(null);
    const [open, setOpen] = useState(false);
    return (
        <PackagePaletteProvider>
            <div ref={setCard}>
                <button type="button" onClick={() => setOpen(true)}>
                    The node
                </button>
                {waiting ? (
                    <PackageMetaHeader
                        descriptor={{ id: node.id, package: node.package! }}
                        request={REQUEST}
                        viewer="editor"
                        suggestionActive={false}
                    />
                ) : null}
            </div>
            {open && card ? (
                <NodeMenu
                    node={card}
                    at={{ x: 0 }}
                    descriptor={node}
                    rows={NOTHING_ELSE}
                    onSelect={jest.fn()}
                    onDismiss={() => setOpen(false)}
                />
            ) : null}
            {rail ? <ToolsMenu /> : null}
        </PackagePaletteProvider>
    );
}

const shows = () =>
    screen.queryAllByRole("menuitem").map((row) => row.textContent!).filter((label) => label.startsWith("Show in "));

function press(label = "Show in Node Catalog") {
    fireEvent.click(screen.getByRole("button", { name: "The node" }));
    expect(shows()).toEqual([label]);
    fireEvent.click(screen.getByRole("menuitem", { name: label }));
    expect(screen.queryByRole("menu")).toBeNull();
}

const nodePalette = () => screen.queryByRole("region", { name: "Package templates" });
const modelPalette = () => screen.queryByRole("region", { name: "Model palette" });
const items = () => scrolledTo.map((element) => element.getAttribute("data-palette-item"));
/** The rows and tiles drawn as the one a node asked for. */
const marked = () =>
    [...document.querySelectorAll('[data-curio-revealed="true"]')].map((row) => row.getAttribute("data-palette-item"));

describe("Show in Node Catalog, in a node's menu", () => {
    test("opens the Node Catalog palette at the node's row, in its package's open section", async () => {
        render(<Canvas type="acme.charts/donuts@1" />);
        press();
        await waitFor(() => expect(items()).toEqual(["acme.charts/donuts@1"]));
        expect(nodePalette()).toContainElement(scrolledTo[0] as HTMLElement);
        expect(scrolledTo[0].closest("details")!.open).toBe(true);
        // The other packages' sections stay as they were, closed.
        expect(document.querySelectorAll("details[open]")).toHaveLength(1);
        expect(marked()).toEqual(["acme.charts/donuts@1"]);
    });

    test("marks one row at a time, the last one asked for", async () => {
        const { rerender } = render(<Canvas type="acme.charts/donuts@1" />);
        press();
        await waitFor(() => expect(marked()).toEqual(["acme.charts/donuts@1"]));
        rerender(<Canvas type="acme.charts/bars@1" />);
        press();
        await waitFor(() => expect(marked()).toEqual(["acme.charts/bars@1"]));
    });

    test("is Show in Built-in nodes for one of Curio's own, whose tile that palette marks", async () => {
        render(<Canvas type="curio.builtin/data-loading@1" />);
        press("Show in Built-in nodes");
        await waitFor(() => expect(marked()).toEqual(["curio.builtin/data-loading@1"]));
        expect(screen.getByRole("region", { name: "Built-in palette" })).toContainElement(scrolledTo[0] as HTMLElement);
    });

    test("is left out where no palette lists the node: a package only the dataflow's owner has, or the notebook view", () => {
        mockListed = mockTypes.filter((one) => !one.id.startsWith("acme.charts/"));
        const { unmount } = render(<Canvas type="acme.charts/donuts@1" />);
        fireEvent.click(screen.getByRole("button", { name: "The node" }));
        expect(screen.getByRole("menu")).toBeInTheDocument();
        expect(shows()).toEqual([]);
        unmount();

        mockListed = mockTypes;
        render(
            <NotebookViewContext.Provider value={{ on: true, laneX: new Map(), cellWidth: 1065, reveal: () => false }}>
                <Canvas type="acme.charts/donuts@1" rail={false} />
            </NotebookViewContext.Provider>,
        );
        fireEvent.click(screen.getByRole("button", { name: "The node" }));
        expect(shows()).toEqual([]);
    });

    test("is where the WAITING pill leads too", async () => {
        render(<Canvas type="acme.charts/donuts@1" waiting />);
        const pill = screen.getByRole("button", { name: "Open package acme.charts@1 in Packages palette" });
        fireEvent.pointerDown(pill, { clientX: 0, clientY: 0 });
        fireEvent.pointerUp(pill, { clientX: 0, clientY: 0 });
        await waitFor(() => expect(items()).toEqual(["acme.charts/donuts@1"]));
        expect(marked()).toEqual(["acme.charts/donuts@1"]);
    });

    test("shows the row again after the palette was closed", async () => {
        render(<Canvas type="acme.maps/heat@1" />);
        press();
        await waitFor(() => expect(items()).toHaveLength(1));
        fireEvent.click(screen.getByRole("button", { name: /node catalog$/i, expanded: true }));
        expect(nodePalette()).toBeNull();
        press();
        await waitFor(() => expect(items()).toEqual(["acme.maps/heat@1", "acme.maps/heat@1"]));
        expect(nodePalette()).not.toBeNull();
    });

    test.each(["acme.charts-north/donuts@1", "acme.charts-south/donuts@1"])(
        "shows %s in its family of forked packages, which lists one of them at a time",
        async (type) => {
            render(<Canvas type={type} />);
            press();
            await waitFor(() => expect(items()).toEqual([type]));
        },
    );

    test("opens the Model Catalog palette at a model's row, for a model's node", async () => {
        render(<Canvas type="model.curio.ddrnet23-slim/image-segmentation@1" />);
        // The palette's list of models is read as the rail draws.
        await screen.findByRole("button", { name: /1\s*model catalog$/i });
        press("Show in Model Catalog");
        await waitFor(() => expect(items()).toEqual([ddrnetPackage().packageId]));
        expect(modelPalette()).toContainElement(scrolledTo[0] as HTMLElement);
        expect(nodePalette()).toBeNull();
    });

    test("with no rail on the page, leaves nothing waiting for it", async () => {
        const { rerender } = render(<Canvas type="acme.charts/donuts@1" rail={false} />);
        press();
        rerender(<Canvas type="acme.charts/donuts@1" />);
        await act(() => new Promise<void>((resolve) => {
            window.requestAnimationFrame(() => window.requestAnimationFrame(() => resolve()));
        }));
        expect(nodePalette()).toBeNull();
        expect(items()).toEqual([]);
    });
});
