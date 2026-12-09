/**
 * Does docs/AGENT-TOOLS.md list every agent tool as it is, and do the guides
 * that send a reader to it link it?
 *
 * The page's table gives each tool's id, the label an agent's details show,
 * what it does, its kind and the catalog agents that use it. The same list,
 * without what each tool does, is `AGENT_TOOLS` in the backend's
 * test_agent_tools_doc.py, which holds it to the tool registry and the
 * manifests Curio ships (the unit tests' image ships no guides). A tool added,
 * relabeled or granted to another agent fails there until that list says so,
 * and here until the table does.
 */
import { read } from "../_support/workflowPaths";

const GUIDE = "docs/AGENT-TOOLS.md";
const TOOLS_TABLE = "| Tool | In an agent's details | What it does | Kind | Used by |";
const AGENT_TOOLS_TEST = "utk_curio/backend/tests/test_agents/test_agent_tools_doc.py";

/** The rows of the table whose header line is *header*, each as its cells. */
function tableRows(doc: string, header: string): string[][] {
    const lines = doc.split("\n");
    const start = lines.indexOf(header);
    if (start < 0) throw new Error(`${GUIDE} has no table headed ${header}`);
    const rows: string[][] = [];
    for (const line of lines.slice(start + 2)) {
        if (!line.startsWith("|")) break;
        rows.push(line.trim().slice(1, -1).split("|").map((cell) => cell.trim()));
    }
    return rows;
}

/** `AGENT_TOOLS` as the backend's test writes it: one tuple of four quoted strings a line. */
function agentTools(): string[][] {
    const source = read(AGENT_TOOLS_TEST);
    const block = /^AGENT_TOOLS = \(\n([\s\S]*?)\n\)/m.exec(source);
    if (!block) throw new Error(`${AGENT_TOOLS_TEST} has no AGENT_TOOLS tuple`);
    return block[1].split("\n").map((line) => {
        const entry = /^ {4}\("([^"]+)", "([^"]+)", "([^"]+)", "([^"]+)"\),$/.exec(line);
        if (!entry) throw new Error(`${AGENT_TOOLS_TEST}: AGENT_TOOLS line not read: ${line}`);
        return entry.slice(1);
    });
}

const doc = read(GUIDE);

describe("the agent tools in docs/AGENT-TOOLS.md", () => {
    test("the backend's test lists the tools", () => {
        expect(agentTools().length).toBeGreaterThan(0);
    });

    test("its table gives each tool's id, label, kind and agents as the backend's list does, in its order", () => {
        const documented = tableRows(doc, TOOLS_TABLE).map((cells) => [
            cells[0].replace(/^`|`$/g, ""), cells[1], cells[3], cells[4],
        ]);
        expect(documented).toEqual(agentTools());
    });

    test("every row has five cells and says what its tool does", () => {
        const rows = tableRows(doc, TOOLS_TABLE);
        expect(rows.length).toBeGreaterThan(0);
        for (const cells of rows) {
            expect(cells).toHaveLength(5);
            expect(cells[2]).not.toBe("");
        }
    });

    test("the page never says job", () => {
        expect(doc).not.toMatch(/\bjobs?\b/i);
    });

    test("the docs index, the Agent Catalog guide and the Skill Catalog guide link it", () => {
        for (const name of ["docs/README.md", "docs/AGENT-CATALOG.md", "docs/SKILL-CATALOG.md"]) {
            expect({ name, links: read(name).includes("](AGENT-TOOLS.md") }).toEqual({ name, links: true });
        }
    });
});
