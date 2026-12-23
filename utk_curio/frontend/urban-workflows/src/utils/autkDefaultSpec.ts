/**
 * Choosing a starter Autark document from the shape of the incoming data.
 *
 * The Autark counterpart of `vegaDefaultSpec.ts`, offered the same way
 * (hook/useStarterSpec): a node with no input stays empty, and once an input
 * arrives, while the editor is still empty, it fills with a complete, readable
 * document chosen from the input's layers, their column roles
 * (utils/starterSpec) and what a layer of one row holds. Explicit and complete:
 * every field the document relies on is written out, so it reads as a lesson
 * in the grammar rather than a minimal one that works by magic.
 *
 * A layer is only offered when it has geometry to draw: an Autark map cannot
 * draw a table without it, so an input with none leaves the editor empty and
 * the node's body says why.
 *
 * Pure, with no autk import, so it is testable under jest.
 */
import autkGrammar from "../contracts/autkGrammar.json";
import visDefaults from "../contracts/visDefaults.json";
import { autkTableName } from "./autkInput";
import { resolveGeometryField } from "./geometryField";
import type { GrammarFrame, GrammarInput } from "./grammarInput";
import { mapTilesInputOf } from "./mapTiledInputs";
import { toRows, type Row } from "./rowSource";
import {
  classifyColumns,
  groupColumns,
  inRange,
  meetsRoles,
  type ColumnRole,
} from "./starterSpec";

/** A drawable layer of the input, as the ladder sees it. */
export type StarterLayer = {
  /** The table the document names it by. */
  name: string;
  /** Its columns, grouped by role. */
  columns: Record<ColumnRole, string[]>;
  /** What its row holds, when it has one row. */
  row?: Row;
  /** The input a map names to draw it as map tiles, when an input's name says it (utils/mapTiledInputs `mapTilesInputOf`). */
  input?: string;
  /** The workspace it is in, when an Autark node handed it on from another than the default one. */
  workspace?: string;
};

export interface AutkStarterRule {
  /** Stable id, asserted in tests and named in docs/USAGE.md. */
  id: string;
  when: (layers: StarterLayer[]) => boolean;
  build: (layers: StarterLayer[]) => Record<string, unknown>;
}

/**
 * Each rule's document past its family key, by rule id. The rule itself (its
 * place in the ladder, the layers, row and columns it needs and the family it
 * writes) is in `autkStarterLadder` of contracts/visDefaults.json, which the
 * agents' shared preamble states too; a test holds these ids to the ladder's,
 * one builder per rule. A builder gets the layers that meet its rule, then the
 * input's others, which only a rule that asks for a row leaves any of. A rule
 * that colors its layer by a column writes the column's type and color map of
 * `starterColoring` in contracts/autkGrammar.json, whatever the input, which
 * the backend reads too (the agents' worked examples leave those lines out of
 * an evaluation's answer).
 */
export const AUTK_STARTER_BUILDERS: Readonly<
  Record<string, (layers: StarterLayer[], others: StarterLayer[]) => Record<string, unknown>>
> = {
  // The first photo, its tiles to select at the zoom its row says nodes read it at, under the layers that are none,
  // as the rest of the ladder draws them. A row that says no zoom leaves it to the photo.
  "map-tiles": ([photo], others) => ({
    basemap: {
      source: { urlTemplate: photo.input, attribution: "" },
      isPick: true,
      ...(Number.isInteger(photo.row?.zoom) ? { pickZoom: photo.row?.zoom } : {}),
    },
    layerRefs: [],
    ...(chooseAutkStarter(others)?.map as object | undefined),
  }),
  layers: (layers) => ({ layerRefs: layers.map((layer) => ({ dataRef: layer.name })) }),
  "geometry+quantitative": ([layer]) => ({
    layerRefs: [{
      dataRef: layer.name,
      title: layer.columns.quantitative[0],
      getFnv: layer.columns.quantitative[0],
      ...autkGrammar.starterColoring["geometry+quantitative"],
    }],
  }),
  "geometry+nominal": ([layer]) => ({
    layerRefs: [{
      dataRef: layer.name,
      title: layer.columns.nominal[0],
      getFnv: layer.columns.nominal[0],
      ...autkGrammar.starterColoring["geometry+nominal"],
    }],
  }),
  geometry: ([layer]) => ({ layerRefs: [{ dataRef: layer.name }] }),
};

/**
 * Is *layer* one row that holds each value of *needs*? True when a rule asks
 * for no row. One that asks for a row draws what the row stands for, not its
 * shape, and names it by its input, so an input's name must say the layer.
 */
function meetsRow(layer: StarterLayer, needs: Readonly<Row> | undefined): boolean {
  if (needs === undefined) return true;
  const { row, input } = layer;
  return row !== undefined && input !== undefined
    && Object.entries(needs).every(([column, value]) => row[column] === value);
}

/**
 * The ladder: first match wins, in the file's order. A rule holds when the
 * input has as many layers as it needs and every layer has the columns it
 * needs, or, when it asks for a row, one of the layers has those columns and is
 * one row that holds it. The prose counterpart is the table in
 * `docs/USAGE.md`; adding or reordering a rule trips `autkDefaultSpec.test.ts`.
 */
export const AUTK_STARTER_RULES: AutkStarterRule[] = visDefaults.autkStarterLadder.map(
  (rule): AutkStarterRule => {
    const meets = (layer: StarterLayer) => meetsRoles(layer.columns, rule.columns) && meetsRow(layer, rule.row);
    return {
      id: rule.id,
      when: (layers) =>
        inRange(layers.length, rule.layers) && (rule.row === undefined ? layers.every(meets) : layers.some(meets)),
      build: (layers) => ({
        [rule.produces]: AUTK_STARTER_BUILDERS[rule.id](
          layers.filter(meets),
          layers.filter((layer) => !meets(layer)),
        ),
      }),
    };
  },
);

/** The document for these layers, or `null` when there is nothing to draw. */
export function chooseAutkStarter(layers: StarterLayer[]): Record<string, unknown> | null {
  const rule = AUTK_STARTER_RULES.find((r) => r.when(layers));
  return rule ? rule.build(layers) : null;
}

/**
 * A frame as a drawable layer, or `null` when it has no geometry or no rows.
 * *frames* is the input it came in, whose other frames say which input names it.
 */
export function starterLayer(frame: GrammarFrame, frames: readonly GrammarFrame[] = [frame]): StarterLayer | null {
  // A raster has bands, not columns; no rule of the ladder is for it.
  if (frame.dataType === "raster") return null;
  const layerOf = (rows: Row[], geometry: string | null): StarterLayer => {
    const input = mapTilesInputOf(frame, frames);
    return {
      name: autkTableName(frame),
      columns: groupColumns(classifyColumns(frame.schema, rows, geometry)),
      // A preview says how many rows the table has when it holds fewer.
      ...(rows.length === 1 && (frame.totalRows ?? 1) === 1 ? { row: rows[0] } : {}),
      ...(input === null ? {} : { input }),
      ...(frame.workspace ? { workspace: frame.workspace } : {}),
    };
  };
  if (frame.dataType === "geodataframe") {
    const features: any[] = frame.payload?.features ?? [];
    if (!features.some((f) => f?.geometry != null)) return null;
    return layerOf(features.map((f) => f?.properties ?? {}), frame.geometryName);
  }
  // A DataFrame: its geometry column, found by value as the input path finds it.
  const rows = toRows({ data: frame.payload });
  const field = resolveGeometryField(rows, null).field;
  if (!field || rows.length === 0) return null;
  return layerOf(rows, field);
}

/**
 * The chosen document as the JSON text the editor should hold, or null. A map
 * or a plot reads the tables of one workspace, so the layers offered are those
 * in the first drawable layer's workspace, and the document names that
 * workspace on its view when it is not the default one.
 */
export function autkStarterText(read: GrammarInput): string | null {
  const drawable = read.frames
    .map((frame) => starterLayer(frame, read.frames))
    .filter((layer): layer is StarterLayer => layer != null);
  const workspace = drawable[0]?.workspace;
  const doc = chooseAutkStarter(drawable.filter((layer) => layer.workspace === workspace));
  if (!doc) return null;
  const inWorkspace = workspace
    ? Object.fromEntries(Object.entries(doc).map(([family, view]) => [family, { workspace, ...(view as object) }]))
    : doc;
  return JSON.stringify(inWorkspace, null, 2);
}
