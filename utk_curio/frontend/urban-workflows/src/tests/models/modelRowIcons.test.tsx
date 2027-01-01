/**
 * A model's row in the Model Catalog's palette shows the icon of each of its
 * nodes, the one their manifest names, as the Node Catalog's rows do: a brain
 * drawn by the row said the same of every model.
 */
import React from "react";
import { act, render } from "@testing-library/react";
import "@testing-library/jest-dom";
import { faCrosshairs, faCube, faObjectUngroup } from "@fortawesome/free-solid-svg-icons";

jest.mock("reactflow", () => ({
  useReactFlow: () => ({ getNodes: () => [] }),
  useStoreApi: () => ({ getState: () => ({ getNodes: () => [], addSelectedNodes: jest.fn() }) }),
}));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));

import { ModelPaletteRow } from "../../components/menus/nodes/modelsPalette/ModelPaletteRow";
import { registerNode } from "../../registry/nodeRegistry";
import type { NodeDescriptor } from "../../registry/types";
import { ddrnetPackage, template } from "../_support/modelPackages";

const SEGMENT = "model.acme.sam/segment@1";
const TRACK = "model.acme.sam/track@1";
const NOT_HERE_YET = "model.acme.sam/count@1";

/** Draws a model's row, and returns what reads its icons. */
function draw(...ids: string[]) {
  const model = ddrnetPackage({ templates: ids.map((id) => template({ id, templateId: id.split(/[/@]/)[1] })) });
  const { container } = render(<ModelPaletteRow model={model} onOpenDetails={jest.fn()} />);
  const avatar = container.querySelector(".packageKindRowDrag")!;
  return () => [...avatar.querySelectorAll("svg")].map((svg) => svg.getAttribute("data-icon"));
}
const drawn = (...ids: string[]) => draw(...ids)();

const register = (id: string, icon: typeof faCube) =>
  registerNode({ id, icon, label: id, category: "computation", source: "package" } as unknown as NodeDescriptor);

beforeAll(() => {
  register(SEGMENT, faObjectUngroup);
  register(TRACK, faCrosshairs);
});

test("one node, its icon", () => {
  expect(drawn(SEGMENT)).toEqual([faObjectUngroup.iconName]);
});

test("several nodes, the icon of each, in order", () => {
  expect(drawn(SEGMENT, TRACK)).toEqual([faObjectUngroup.iconName, faCrosshairs.iconName]);
});

test("a node the registry has not read yet, the cube, and its icon once it has", () => {
  const icons = draw(NOT_HERE_YET);
  expect(icons()).toEqual([faCube.iconName]);
  act(() => register(NOT_HERE_YET, faCrosshairs));
  expect(icons()).toEqual([faCrosshairs.iconName]);
});
