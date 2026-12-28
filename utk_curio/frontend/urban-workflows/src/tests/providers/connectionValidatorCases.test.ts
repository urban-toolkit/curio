/**
 * The cases in ConnectionValidator.cases.json, run through the canvas's own
 * checkBoxCompatibility, which every connection a person draws goes through.
 * backend/tests/test_agents/test_plan_topology.py runs the same file through
 * agents/domain/plan_topology.data_edge_problems, which judges the
 * connections of an agent's plan and the inputs of its new node.
 */
import fs from "fs";
import path from "path";

type Ports = Array<{ types: string[] }>;
const mockDescriptors = new Map<string, { inputPorts: Ports; outputPorts: Ports }>();
jest.mock("../../registry", () => ({ tryGetNodeDescriptor: (type: string) => mockDescriptors.get(type) }));

import { ConnectionValidator } from "../../ConnectionValidator";

interface ConnectionCase {
  name: string;
  hands: string[][];
  reads: string[][];
  why: string | null;
}

const CASES: ConnectionCase[] = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../../ConnectionValidator.cases.json"), "utf8"),
).cases;

const ports = (types: string[][]): Ports => types.map((port) => ({ types: port }));
const draws = (source: string, target: string) => ConnectionValidator.checkBoxCompatibility(source as any, target as any);

beforeEach(() => mockDescriptors.clear());

test.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, c) => {
  mockDescriptors.set("test.ports/source", { inputPorts: [], outputPorts: ports(c.hands) });
  mockDescriptors.set("test.ports/target", { inputPorts: ports(c.reads), outputPorts: [] });

  expect(draws("test.ports/source", "test.ports/target")).toBe(c.why === null);
});

test("a type the page does not know, and a node that takes no input, draw no connection", () => {
  mockDescriptors.set("test.ports/table", { inputPorts: ports([["DATAFRAME"]]), outputPorts: ports([["DATAFRAME"]]) });
  mockDescriptors.set("test.ports/note", { inputPorts: [], outputPorts: [] });

  expect(draws("test.ports/table", "test.ports/table")).toBe(true);
  expect(draws("test.ports/gone", "test.ports/table")).toBe(false);
  expect(draws("test.ports/table", "test.ports/gone")).toBe(false);
  expect(draws("test.ports/table", "test.ports/note")).toBe(false);
});
