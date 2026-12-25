import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import "@testing-library/jest-dom";

/**
 * Pins the drag contract of a package palette row.
 *
 * The row is the only way to put a package's node on the canvas, and until now
 * nothing identified it: the palette carries a package-level
 * ``data-pkg-palette-coords`` anchor, but the per-kind rows inside it were
 * anonymous, so an e2e test could not say "drag *this* kind".
 *
 * ``data-pkg-template-id`` fixes that, and the invariant worth guarding is not
 * that the attribute exists but that it stays EQUAL to the descriptor id the row
 * writes into ``dataTransfer``. A test that drags the row addressed by the
 * attribute and a canvas that creates the node from the payload must agree, or
 * the e2e helper silently drops the wrong node type on the pane.
 */

jest.mock("reactflow", () => ({
    useStoreApi: () => ({ getState: () => ({ getNodes: () => [], addSelectedNodes: jest.fn() }) }),
}));

import { PackageTemplateRow } from "../../../components/menus/nodes/toolsMenuPackagePalette/PackagePaletteRows";

const descriptor = (overrides: Record<string, any> = {}) =>
    ({
        id: "acme.shapes/hexbin@1",
        label: "Hexbin",
        description: "Bin points into hexagons",
        icon: "circle",
        category: "computation",
        ...overrides,
    }) as any;

const draggedRow = (templateId: string) =>
    document.querySelector(`[data-pkg-template-id="${templateId}"]`) as HTMLElement | null;

describe("PackageTemplateRow drag identity", () => {
    test("the row that drags is addressable by its descriptor id", () => {
        render(<PackageTemplateRow desc={descriptor()} />);
        const row = draggedRow("acme.shapes/hexbin@1");
        expect(row).not.toBeNull();
        expect(row).toHaveAttribute("draggable");
    });

    test("the attribute and the dataTransfer payload carry the same id", () => {
        // The whole point of the attribute: address the row by X, and the canvas
        // receives X. Asserting both halves in one test is what keeps them from
        // drifting apart.
        render(<PackageTemplateRow desc={descriptor()} />);
        const row = draggedRow("acme.shapes/hexbin@1")!;

        const written: Record<string, string> = {};
        fireEvent.dragStart(row, {
            dataTransfer: {
                setData: (type: string, value: string) => {
                    written[type] = value;
                },
            },
        });

        expect(written["application/reactflow"]).toBe(
            row.getAttribute("data-pkg-template-id"),
        );
        expect(written["application/reactflow"]).toBe("acme.shapes/hexbin@1");
    });

    test("two rows of one label drag their own ids, by the label too", () => {
        // Two rows of the same package can differ only by descriptor id, so a
        // test must not fall back to matching on label text.
        render(
            <>
                <PackageTemplateRow desc={descriptor()} />
                <PackageTemplateRow desc={descriptor({ id: "acme.shapes/hexbin-3d@1" })} />
            </>,
        );
        const rows = screen.getAllByText("Hexbin").map((label) => label.closest('[draggable="true"]'));
        expect(rows).toEqual([draggedRow("acme.shapes/hexbin@1"), draggedRow("acme.shapes/hexbin-3d@1")]);
        expect(rows[0]).not.toBe(rows[1]);
    });
});
