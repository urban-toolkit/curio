/**
 * What a document calls the tables an Autark node is fed, told from what feeds
 * the node, with no page: the server asks it in Node
 * (adapters/node/autkDataCompileServer) of a map an agent wrote below a step
 * that runs code. The step ran, so its stored output says its tables, and
 * Solve refuses a map that draws none of them.
 *
 * No rule of its own: what feeds the node goes through the Data Pools and the
 * views between as on the canvas (utils/inputTabs), is read as a map reads its
 * input (`readAutkCircles`), and each table is called what a map calls it
 * (`namedFrames`, `namesOf`). tablesFed.cases.json holds the cases the page,
 * this and the server run.
 */
import { namedFrames, namesOf, readAutkCircles } from "./autkInput";
import { normalizeFlowInput, rowsAlone } from "./flowOutputRef";
import { withNoRows } from "./grammarInput";
import { nodeInputFromSlots } from "./inputSlots";
import { inputsOf, poolHandsOn, readInputTabs, tabsInAll } from "./inputTabs";

/**
 * What one circle of a node is fed: a stored output, by its artifact; what a
 * Data Pool, or a view, hands on of what its own circles are fed; or the
 * tables the document of an Autark node says it hands on.
 */
export type Feed =
  | { path: string; dataType?: string }
  | { pool: Feed[] }
  | { view: Feed[] }
  | { tables: Array<{ name: string; workspace?: string | null }> };

/** A table a node is fed: its workspace, null for the default one, and every name a document can read it by there, its own first. */
export type FedTable = { workspace: string | null; names: string[] };

/** The one row of a table a document says: nothing of its rows is known, and a pool gives one with none no tab. */
const A_ROW = { type: "FeatureCollection", features: [{ type: "Feature", geometry: null as null, properties: {} }] };

/** What a node reads of its circles, each holding one of *held* (utils/inputSlots). */
const inputOf = (held: unknown[]): unknown => nodeInputFromSlots(held, held.map((_one, circle) => circle));

/** What a Data Pool of *input* hands on, as hook/useTableData has it. */
async function pooled(input: unknown): Promise<unknown> {
  const reads = await readInputTabs(inputsOf(input));
  if (reads.some(({ failed }) => failed)) throw new Error("An input of a Data Pool could not be read.");
  const { tabs, noRows } = tabsInAll(input, reads);
  return poolHandsOn(input, reads, tabs.map((tab) => rowsAlone(tab)), noRows);
}

/** What each of *feeds* puts on its circle, as the canvas holds it. */
function handedOn(feeds: readonly Feed[]): Promise<unknown[]> {
  return Promise.all(feeds.map(async (feed) => {
    if ("path" in feed) return normalizeFlowInput(feed);
    if ("tables" in feed) {
      const data = feed.tables.map(({ name, workspace }) => (
        { dataType: "geodataframe", data: A_ROW, layerName: name, ...(workspace ? { workspace } : {}) }));
      return { dataType: "outputs", data };
    }
    const input = inputOf(await handedOn("pool" in feed ? feed.pool : feed.view));
    return normalizeFlowInput("pool" in feed ? await pooled(input) : input);
  }));
}

/**
 * The tables a node whose circles are fed *feeds*, in their order, is fed, and
 * the data type of what each circle holds (`kinds`), which a layer chip of its
 * document goes by.
 */
export async function tablesFed(feeds: readonly Feed[]): Promise<{ tables: FedTable[]; kinds: Array<string | null> }> {
  const held = await handedOn(feeds);
  const { frames } = withNoRows(await readAutkCircles(inputOf(held)));
  return {
    // The name a table shares with an earlier input's of its workspace is that one's.
    tables: namedFrames(frames).map(({ frame, name, earlier }) => ({
      workspace: frame.workspace ?? null,
      names: [...new Set(namesOf(frame, frames, name).slice(earlier === undefined ? 0 : 1))],
    })).filter(({ names }) => names.length > 0),
    kinds: held.map((one) => (one as { dataType?: string } | null)?.dataType ?? null),
  };
}
