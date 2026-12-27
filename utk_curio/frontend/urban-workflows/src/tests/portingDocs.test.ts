/**
 * Does docs/PORTING.md say what is so?
 *
 * The guide takes a paper to a use case that ships with Curio, and Tile2Net's
 * port runs through it. Here every link it gives reaches a file and every
 * anchor a heading; every file it names in code is in the repository; the
 * limits it states are the user guide's; its last section names each node of
 * examples 41 and 42 once, by its type and its name; every use case that ports
 * a paper cites it in the form the guide gives; and the guides a reader comes
 * from link to it. The backend suite runs in the CI image, which ships no
 * guides, so this check lives here.
 */
import * as fs from "fs";
import * as path from "path";

import { DOCS, brokenLinks, links, prose } from "./_support/guides";
import { REPO_ROOT, read } from "./_support/workflowPaths";

/** What it names in code that is no file of Curio's: Autark's files, and forms of a name. */
const NOT_CURIOS = [
  "data.ts", "db.ts", "sql.ts", "compute.ts", "*.wgsl", "map.ts", "plot.ts", "ui.ts", "app.ts",
  ".md", "docs/examples/<number>-<name>.json",
];
/** The dataflows Tile2Net's port became. */
const PORT = ["41-tile2net-south-loop-sidewalks", "42-west-loop-sidewalk-review"];
/** The use cases that port no paper: one of Curio's own, and a workshop team's
 *  analyses, whose repository its walkthrough links. */
const NO_PAPER = ["09-heterogeneous-data-linked-views", "32-sage-idot-rail-crossings"];
/** A line that cites a paper, in the form the guide gives. */
const CITATION = /^Paper: .+ \[[^\]]+\]\(https:\/\/doi\.org\/10\.\d{4,}\/[^)\s]+\)\. .+, \d{4}\.$/gm;

interface Template { id: string; label: string }
interface DataflowNode { type: string; title: string }

function guide(): string {
  return read("docs/PORTING.md");
}

/** The names in backticks in *text*, each once. */
function ticked(text: string): string[] {
  return Array.from(new Set(Array.from(text.matchAll(/`([^`\n]+)`/g), (match) => match[1])));
}

/** The name of every file under *dir*, a folder of the repository. */
function namesUnder(dir: string): string[] {
  return fs.readdirSync(path.join(REPO_ROOT, dir), { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory() ? namesUnder(path.join(dir, entry.name)) : [entry.name],
  );
}

/** What the Node and Model Catalogs call each node type of *packages*, by its canonical id. */
function labels(packages: string[]): Map<string, string> {
  return new Map(packages.flatMap((dir) => {
    const manifest = JSON.parse(read(`packages/${dir}/manifest.json`)) as { id: string; templates: Template[] };
    return manifest.templates.map((template): [string, string] => [`${manifest.id}/${template.id}`, template.label]);
  }));
}

/** The rows of the two tables of the guide's last section: the node's cell and the New cell. */
function portRows(): Array<{ node: string; made: string }> {
  const text = guide();
  const start = text.search(/^## 15\. /m);
  expect(start).toBeGreaterThan(0);
  return text.slice(start).split("\n")
    .filter((line) => line.startsWith("| "))
    .map((line) => line.split("|").slice(1, -1).map((cell) => cell.trim()))
    .filter((cells) => cells[3] !== "New")
    .map((cells) => ({ node: cells[2], made: cells[3] }));
}

/** The names of nodes in a cell: what it sets in italics, not in bold. */
function nodeNames(cell: string): string[] {
  return Array.from(cell.matchAll(/(?<!\*)\*([^*]+)\*(?!\*)/g), (match) => match[1]);
}

function citations(file: string): string[] {
  return read(file).match(CITATION) ?? [];
}

test("every link reaches a file of the repository, and every anchor a heading", () => {
  const text = guide();
  expect(links(text).length).toBeGreaterThan(40);
  expect(brokenLinks(text)).toEqual([]);
  const sections = Array.from(text.matchAll(/\[[Ss]ection (\d+)\]\(#(\d+)-/g));
  expect(sections.length).toBeGreaterThan(3);
  expect(sections.filter(([, said, reached]) => said !== reached).map(([link]) => link)).toEqual([]);
});

test("every file it names in code is in the repository", () => {
  const named = ticked(prose(guide())).filter((name) => /\.[a-z0-9]+$/.test(name) && !/\s/.test(name));
  expect(NOT_CURIOS.filter((name) => !named.includes(name))).toEqual([]);
  const here = new Set([
    ...["", "docs/examples", "scripts"].flatMap((dir) => fs.readdirSync(path.join(REPO_ROOT, dir))),
    ...namesUnder("packages/model.curio.tile2net@1"),
    ...namesUnder("utk_curio/backend/tests"),
  ]);
  const curios = named.filter((name) => !NOT_CURIOS.includes(name));
  expect(curios.length).toBeGreaterThan(10);
  expect(curios.filter((name) =>
    name.includes("/") ? !fs.existsSync(path.join(REPO_ROOT, name)) : !here.has(name),
  )).toEqual([]);
});

test("the limits it states are the ones the user guide gives", () => {
  const usage = fs.readFileSync(path.join(DOCS, "USAGE.md"), "utf-8");
  const seconds = usage.match(/^\| `--exec-memory-mb` \/ `--exec-timeout` \/ `--exec-parallelism` \| \d+ \/ (\d+) \//m);
  const megabytes = usage.match(/too large to travel with the\s+page \((\d+) MB\)/);
  expect(seconds).not.toBeNull();
  expect(megabytes).not.toBeNull();
  expect(guide()).toContain(`stops a node after ${Number((seconds as RegExpMatchArray)[1]) / 60} minutes`);
  expect(guide()).toContain(`carries at most ${(megabytes as RegExpMatchArray)[1]} MB of data`);
});

test("its last section names each node of 41 and 42 once, by its type and its name", () => {
  const nodes = PORT.flatMap((key) =>
    (JSON.parse(read(`docs/examples/${key}.json`)) as { dataflow: { nodes: DataflowNode[] } }).dataflow.nodes,
  );
  const rows = portRows().filter((row) => row.made.includes("node"));
  expect(rows.flatMap((row) => nodeNames(row.node)).sort())
    .toEqual(Array.from(new Set(nodes.map((node) => node.title))).sort());
  for (const row of rows) {
    const made = row.made.match(/(\d+) nodes/);
    expect([row.node, nodeNames(row.node).length]).toEqual([row.node, made ? Number(made[1]) : 1]);
  }

  const typeLabels = labels(["curio.builtin@1", "model.curio.tile2net@1"]);
  for (const node of nodes) {
    const label = typeLabels.get(node.type) as string;
    const row = rows.find((candidate) => nodeNames(candidate.node).includes(node.title)) as { node: string; made: string };
    const isNewType = node.type.startsWith("model.curio.tile2net/");
    expect(row.node).toContain(isNewType ? `**${label}**` : label);
    expect([node.title, row.made === "node type"]).toEqual([node.title, isNewType]);
  }
  const ofNewTypes = nodes.filter((node) => node.type.startsWith("model.curio.tile2net/")).length;
  expect(ofNewTypes).toBe(3);
  expect(guide()).toContain(`41 and 42 have ${nodes.length} nodes. Three are of the two node types that the port added`);
  expect(guide()).toContain(`The other ${nodes.length - ofNewTypes} are of types that Curio had.`);
});

test("every use case that ports a paper cites it once, in the form it gives, as its package's page does", () => {
  expect(guide()).toContain("`Paper: <authors>. [<title>](https://doi.org/<DOI>). <venue>, <year>.`");
  const { useCases } = JSON.parse(read("docs/examples/use-cases.json")) as { useCases: string[] };
  expect(useCases).toEqual(expect.arrayContaining([...PORT, ...NO_PAPER]));
  for (const key of useCases) {
    expect([key, citations(`docs/examples/${key}.md`).length]).toEqual([key, NO_PAPER.includes(key) ? 0 : 1]);
  }
  expect(citations("packages/model.scout.deep-umbra@1/README.md"))
    .toEqual(citations("docs/examples/24-scout-shadow-model-chicago-loop.md"));
  for (const key of PORT) {
    expect(citations("packages/model.curio.tile2net@1/README.md")).toEqual(citations(`docs/examples/${key}.md`));
  }
});

test("the guides a reader comes from link to it, and AGENTS.md names it", () => {
  for (const name of ["README.md", "CONTRIBUTING.md", "EXTENDING.md", "BRINGING-MODELS.md", "AUTHORING-NODES.md"]) {
    expect(read(`docs/${name}`)).toContain("](PORTING.md");
  }
  expect(read("AGENTS.md")).toContain("`docs/PORTING.md`");
});
