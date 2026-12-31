import React from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom";

import type { NodeDescriptor } from "../../registry/types";
import { ddrnetPackage } from "../_support/modelPackages";

/**
 * A click on a node's PACKAGE button shows where the node comes from: the tool
 * rail opens the palette that lists it and scrolls to its row, its package's
 * section open. The rail, the Node Catalog palette and the Model Catalog
 * palette are the real ones.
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
jest.mock("../../registry", () => ({
    getPaletteNodeTypes: () => mockTypes,
    subscribeToRegistry: () => () => {},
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
import { PackageMetaHeader } from "../../components/packages/editing/PackageMetaHeader";
import { PackagePaletteProvider } from "../../providers/packages/PackagePaletteContext";

/** Every element the page was scrolled to, in order. */
let scrolledTo: Element[] = [];

beforeEach(() => {
    scrolledTo = [];
    sessionStorage.clear();
    Element.prototype.scrollIntoView = function () {
        scrolledTo.push(this);
    };
});

function Canvas({ type, rail = true }: { type: string; rail?: boolean }) {
    const node = mockTypes.find((one) => one.id === type) as unknown as NodeDescriptor;
    return (
        <PackagePaletteProvider>
            <PackageMetaHeader
                pkg={node.package!}
                nodeType={node.id}
                category={node.category}
                suggestionActive={false}
            />
            {rail ? <ToolsMenu /> : null}
        </PackagePaletteProvider>
    );
}

function press() {
    const button = screen.getByRole("button", { name: /^Open package / });
    fireEvent.pointerDown(button, { clientX: 0, clientY: 0 });
    fireEvent.pointerUp(button, { clientX: 0, clientY: 0 });
}

const nodePalette = () => screen.queryByRole("region", { name: "Package templates" });
const modelPalette = () => screen.queryByRole("region", { name: "Model palette" });
const items = () => scrolledTo.map((element) => element.getAttribute("data-palette-item"));

describe("a click on a node's PACKAGE button", () => {
    test("opens the Node Catalog palette at the node's row, in its package's open section", async () => {
        render(<Canvas type="acme.charts/donuts@1" />);
        press();
        await waitFor(() => expect(items()).toEqual(["acme.charts/donuts@1"]));
        expect(nodePalette()).toContainElement(scrolledTo[0] as HTMLElement);
        expect(scrolledTo[0].closest("details")!.open).toBe(true);
        // The other packages' sections stay as they were, closed.
        expect(document.querySelectorAll("details[open]")).toHaveLength(1);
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
        press();
        await waitFor(() => expect(items()).toEqual([ddrnetPackage().packageId]));
        expect(modelPalette()).toContainElement(scrolledTo[0] as HTMLElement);
        expect(nodePalette()).toBeNull();
    });

    test("with no rail on the page, as in the notebook view, leaves nothing waiting for it", async () => {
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
