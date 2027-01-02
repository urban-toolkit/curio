/**
 * What an Autark map draws when Map Editor nodes feed it (#662), before and
 * after Commit edits: for each of its circles a Map Editor node feeds on a
 * data edge, that node's own input with the edits its code holds, as the
 * node's run hands it on (`curio_edit_features`): every layer under the name
 * the run gives it, edited by `applyFeatureEdits`, the node's new layers after
 * them. Every other circle draws as it came, and so does a circle whose node
 * cannot read its code, or has not been fed. The map still hands on what it
 * was fed: the edits the last Commit ran.
 *
 * Each frame of a circle is what the map reads from that node's output: the
 * output is made here as the run makes it, then read by `framesFromPayload`,
 * as the map reads the output the run stores, so the map's tables keep their
 * names whether it draws the edits made now or those the last run made.
 */
import { inputTableName, nameOnCircle } from "../../contracts/autkGrammar";
import { interactionHandleView } from "../../contracts/interactionEdges";
import { autkSourcesFrom, byTheirCircles, namedFrames, namesOf } from "../autkInput";
import { systemCode } from "../geoCrs";
import { framesFromPayload, rasterAsItCame, withNoRows, type GrammarFrame, type GrammarInput } from "../grammarInput";
import { inputSlotOf, wiredInputSlots } from "../inputSlots";
import { editedCollection } from "./applyEdits";
import {
  NEW_LAYER_KEY,
  readEditFeaturesCode,
  type EditFeaturesSettings,
  type FeatureEdit,
  type NewLayerGeometry,
} from "./editFeatures";
import { placedEdits, proj4Has, systemsToLearn } from "./layerCoordinates";
import { circlesInto, isInteraction, isInteractionEdge, nodeCode } from "./mapLayerEdits";

/** The Autark layer type a new layer's features are drawn as (`NEW_LAYER_TYPES` in `feature_edits.py`). */
const NEW_LAYER_TYPES: Record<NewLayerGeometry, string> = { Point: "points", LineString: "polylines", Polygon: "polygons" };

/** A Map Editor node feeding one of a map's circles. */
export interface EditFeed {
  nodeId: string;
  /** The circle's place among the map's wired circles. */
  position: number;
  /** Whether the map has more than one wired circle, so its input is their bundle. */
  several: boolean;
  /** How many wired circles the map has, when that is known. */
  among?: number;
  /** What the node is fed. */
  input: unknown;
  /** The edits its code holds. */
  settings: EditFeaturesSettings | undefined;
  /** How many circles its code hands the step (`by_input` with more than one). */
  circles: number;
}

/** Whether a Map Editor node feeds *mapId* on a data edge, whatever its code holds. */
export function fedByInteraction(mapId: string, nodes: readonly any[], edges: readonly any[]): boolean {
  return edges.some((edge) => edge.target === mapId && !isInteractionEdge(edge) && isInteraction(nodes.find((n) => n.id === edge.source)));
}

/**
 * The view of the Autark node *mapId* a Map Editor node edits: the one the
 * interaction edge between the two names at the map node's end
 * (`in/out@<id>`), the first such edge's; null when it names none, and the
 * Map Editor works on the node's first map.
 */
export function editedMapView(mapId: string, nodes: readonly any[], edges: readonly any[]): string | null {
  for (const edge of edges) {
    if (!isInteractionEdge(edge)) continue;
    const other = edge.source === mapId ? edge.target : edge.target === mapId ? edge.source : null;
    if (other === null || !isInteraction(nodes.find((n) => n.id === other))) continue;
    const view = interactionHandleView(edge.source === mapId ? edge.sourceHandle : edge.targetHandle);
    if (view !== null) return view;
  }
  return null;
}

/**
 * The circles of *mapId* that Map Editor nodes feed, each with what its node
 * holds. A node whose code it cannot read, or that has not been fed, is left
 * out: the map draws what it handed on.
 */
export function editFeedsOf(mapId: string, nodes: readonly any[], edges: readonly any[]): EditFeed[] {
  const wired = wiredInputSlots(edges as any[], mapId);
  const out: EditFeed[] = [];
  for (const edge of edges) {
    if (edge.target !== mapId || isInteractionEdge(edge)) continue;
    const node = nodes.find((n) => n.id === edge.source);
    if (!isInteraction(node)) continue;
    const position = wired.indexOf(inputSlotOf(edge.targetHandle));
    const input = node.data?.input;
    const read = readEditFeaturesCode(nodeCode(node.data));
    if (position < 0 || input == null || input === "" || "problem" in read) continue;
    out.push({
      nodeId: node.id,
      position,
      several: wired.length > 1,
      among: wired.length,
      input,
      settings: read.settings,
      circles: read.circles ?? circlesInto(node.id, edges),
    });
  }
  return out;
}

/** A key for what *feeds* make the map draw: it draws again when it changes. */
export function feedsVersion(feeds: readonly EditFeed[]): string {
  return JSON.stringify(feeds.map((feed) => [feed.nodeId, feed.position, feed.several, feed.circles, feed.input, feed.settings ?? null]));
}

/**
 * Whether the node hands on each layer of its input, *frames*, under a name of
 * its own, one place after the other: with several circles, or once a view
 * gathered inputs of which one brings several layers (`by_its_inputs` in
 * `feature_edits.py`), which the map counts by input.
 */
function namesEach(circles: number, frames: readonly GrammarFrame[]): boolean {
  return circles > 1 || new Set(frames.map(({ index }) => index)).size < frames.length;
}

/**
 * The table the map reads the layer *table* of a node's input by, when the
 * node, whose input is *frames* (that one layer alone, when left out), feeds
 * the map's circle *feed*: the name the map gives it there (`namedFrames`),
 * where a node that hands the step several circles names every layer and hands
 * each on in a place of its own. Of the other names a document can read it by
 * (`namesOf`), the one the map *draws*, but none that is another circle's number
 * (`byTheirCircles`).
 */
export function mapTableName(
  table: string,
  ownName: boolean,
  feed: Pick<EditFeed, "position" | "several" | "among" | "circles">,
  frames: readonly GrammarFrame[] = [{ name: ownName ? table : null, fromBundle: false, index: 0, circle: 0 } as GrammarFrame],
  draws: (name: string) => boolean = () => false,
): string {
  const own = namedFrames(frames);
  const at = own.findIndex(({ name }) => name === table);
  if (at < 0) return table;
  const each = namesEach(feed.circles, frames);
  const handed = own.map(({ frame, name }, i) => (each ? { ...frame, name, index: i, circle: i } : frame));
  const among = feed.among ?? 1;
  const there = byTheirCircles({ frames: circleFrames(null, { frames: handed }, feed) }, among).frames;
  const names = namesOf(there[at], there, namedFrames(there)[at].name)
    .filter((name) => among < 2 || nameOnCircle(name, feed.position, among) === name);
  return names.find(draws) ?? names[0];
}

/** *crs*, a CRS the node's code names (`EPSG:4326`), as the GeoJSON `crs` a layer names. */
function geojsonCrs(crs: string | undefined): unknown {
  const code = systemCode(crs);
  return code ? { type: "name", properties: { name: `urn:ogc:def:crs:${code.replace(":", "::")}` } } : undefined;
}

/** The layer each edit applies to: the one it names, else the node's, else the only one there is. */
function targetOf(edit: FeatureEdit, settings: EditFeaturesSettings, only: string | undefined): string | undefined {
  return edit.layer ?? settings.layer ?? only;
}

/**
 * The value the node's run hands on (`curio_edit_features`), from its input
 * as read: null when it hands the input on as it came, which the map reads as
 * it is. A raster, and a table the map draws nothing of, go on as they came,
 * between the layers they came between. A shape goes into its layer's
 * coordinate system (`placedEdits`); *lacking*, when given, takes the systems
 * the page has yet to learn for that.
 */
export function editedOutput(read: GrammarInput, feed: Pick<EditFeed, "settings" | "circles">, lacking?: Set<string>): unknown {
  const settings = feed.settings ?? {};
  const edits = settings.edits ?? [];
  const newLayers = settings.newLayers ?? [];
  const byInput = namesEach(feed.circles, read.frames);
  if (edits.length === 0 && newLayers.length === 0 && !byInput) return null;
  // Each layer as the data holds it, as the run edits it: a buildings layer's
  // heights as handed on, which the map reads as it reads the run's output.
  const { sources } = autkSourcesFrom(read, {}, { alias: false, asHeld: true });
  const only = sources.length === 1 ? sources[0].outputTableName : undefined;
  const withEdits = (fc: any, mine: FeatureEdit[], key: string): any => {
    systemsToLearn(mine, fc, settings.crs).forEach((code) => lacking?.add(code));
    return editedCollection(fc, placedEdits(mine, fc, settings.crs), key);
  };
  const edited = new Set<string>();
  const envelopes: any[] = [];
  for (const { frame, name, earlier } of namedFrames(read.frames)) {
    const source = earlier === undefined
      ? sources.find((one) => one.outputTableName === name && one.workspace === frame.workspace)
      : undefined;
    // An edit names a layer by its name alone: of two, in two workspaces, the
    // first takes it, as in the run.
    const mine = source && !edited.has(name) ? edits.filter((edit) => targetOf(edit, settings, only) === name) : [];
    if (source) edited.add(name);
    const key = settings.keys?.[name] ?? settings.key;
    // A Python raster is read by a text in `data`, its file's, which one that came by its artifact alone lacks.
    const held = frame.dataType === "raster" ? { data: "", ...rasterAsItCame(frame.payload) } : {
      dataType: source ? "geodataframe" : frame.dataType,
      data: source && mine.length > 0 && key
        ? withEdits(source.geojsonObject, mine, key)
        : source?.geojsonObject ?? frame.payload,
      ...(frame.layerType ? { layerType: frame.layerType } : {}),
      // A layer in another workspace than the default one stays in it.
      ...(frame.workspace ? { workspace: frame.workspace } : {}),
    };
    // An unnamed layer goes by its place among what one input brings, a value before it among them.
    while (!byInput && envelopes.length < frame.index) envelopes.push(null);
    const layerName = byInput ? name : frame.name;
    envelopes.push(layerName ? { ...held, layerName } : held);
  }
  const crs = geojsonCrs(settings.crs) ?? (sources.find((source) => (source.geojsonObject as any)?.crs)?.geojsonObject as any)?.crs;
  // A new layer is made in the workspace every layer of the input shares, so
  // the map that reads that workspace draws it; else in the default one.
  const workspaces = new Set(sources.map((source) => source.workspace));
  const shared = workspaces.size === 1 ? [...workspaces][0] : undefined;
  for (const def of newLayers) {
    const mine = edits.filter((edit) => targetOf(edit, settings, only) === def.name);
    // In the CRS the run gives a new layer, which its shapes are checked in, and marked as the run marks it.
    const metadata = { curioMapEditor: { made: true } };
    const fc = withEdits({ type: "FeatureCollection", features: [], ...(crs ? { crs } : {}), metadata }, mine, NEW_LAYER_KEY);
    envelopes.push({
      dataType: "geodataframe",
      data: fc,
      layerName: def.name,
      layerType: NEW_LAYER_TYPES[def.geometry],
      ...(shared ? { workspace: shared } : {}),
    });
  }
  return envelopes.length === 1 ? envelopes[0] : { dataType: "outputs", data: envelopes };
}

/** The frames the map reads from the circle *feed* when its node hands on *value* (null: its input as it came). */
function circleFrames(value: unknown, read: GrammarInput, feed: Pick<EditFeed, "position" | "several">): GrammarFrame[] {
  const frames = value === null ? read.frames : framesFromPayload(value, { rasters: true }).frames;
  return feed.several ? frames.map((frame) => ({ ...frame, fromBundle: true, index: feed.position, circle: feed.position })) : frames;
}

/**
 * The map's input as it draws it: *own*, its input as read, with each circle
 * *feeds* names drawn from its node's input with the edits its code holds
 * (`readFed` reads a node's input). A circle whose node's input cannot be
 * read, or whose edits cannot apply (a run refuses them), draws as it came.
 */
export async function drawnInput(
  own: GrammarInput,
  feeds: readonly EditFeed[],
  readFed: (input: unknown) => Promise<GrammarInput>,
): Promise<GrammarInput> {
  if (feeds.length === 0) return own;
  let frames = [...own.frames];
  let drew = false;
  for (const feed of feeds) {
    let read: GrammarInput;
    try {
      // The run hands on the tables with no rows of a Data Pool above it too, each in its place.
      read = withNoRows(await readFed(feed.input));
    } catch {
      continue;
    }
    if (read.emptyReason) continue;
    let made: GrammarFrame[];
    try {
      const lacking = new Set<string>();
      let value = editedOutput(read, feed, lacking);
      if (lacking.size > 0) {
        await Promise.all([...lacking].map(proj4Has));
        value = editedOutput(read, feed);
      }
      made = circleFrames(value, read, feed);
    } catch {
      continue;
    }
    frames = feed.several ? frames.filter((frame) => frame.circle !== feed.position) : [];
    frames.push(...made);
    drew = true;
  }
  if (!drew) return own;
  frames.sort((a, b) => a.circle - b.circle || a.index - b.index);
  const { emptyReason: _reason, detail: _detail, ...rest } = own;
  return frames.length > 0 ? { ...rest, frames } : { ...own, frames };
}

/** The new layers *feeds* make, by the table the map reads each by. */
export function newLayerTables(feeds: readonly EditFeed[]): string[] {
  return feeds.flatMap((feed) => (feed.settings?.newLayers ?? []).map((def) => def.name));
}
