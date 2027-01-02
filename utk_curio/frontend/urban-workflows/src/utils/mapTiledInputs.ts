/**
 * The inputs the maps of an Autark document draw as map tiles
 * (contracts/autkGrammar `autkMapTiles`): the stored output each names, which
 * the page asks the server for (services/api `mintMapTiles`), and the node's
 * input without those nothing else of the document reads, which the page
 * never loads: the server draws their tiles from their files.
 *
 * `input_<k>` names here what it names to a layer (utils/autkInput
 * `autkSourcesFrom`): what circle k brings, one of the layers a single input
 * holds, by its place, or a named layer that is all its input brings.
 *
 * A read of the whole input is the caller's to make and to keep. Only
 * `readerForDraws` reads anything itself: what is left of an input.
 */
import { autkTableKey } from "../adapters/node/autkDataCompile";
import { autkMapTiles, autkMapTilesOnly, autkMapTilesProblem, inputTableName, nameOnCircle } from "../contracts/autkGrammar";
import {
  autkTableName, documentTableRefs, isAllItsInputBrings, madeTables, namesOf, ownTableNames, readAutkCircles, sectionInputRefs,
} from "./autkInput";
import { sandboxArtifactId } from "./flowOutputRef";
import { namedByAnother, storedPlaceOf, type GrammarFrame, type GrammarInput } from "./grammarInput";
import { circlesIn, ofAsManyCircles } from "./inputSlots";
import { withEveryTab } from "./poolNumbers";

/**
 * A stored output, for a page to name to the server: its artifact, its place
 * there when that holds several, and, for a raster an Autark node handed on,
 * the output that named it (utils/grammarInput `RasterPayload`).
 */
export type StoredOutput = { fileName: string; part: number | null; namedBy?: string };

/** The outputs that are one table or one raster, which their references say. */
const ONE_OUTPUT = new Set(["dataframe", "geodataframe", "raster"]);

const isOneOutput = (item: any): boolean => typeof item?.dataType === "string" && ONE_OUTPUT.has(item.dataType);

/** What each circle of *input* brings: the items of a bundle of several, a Data Pool's tables with no rows in their places, else the one. */
function circlesOf(input: any): any[] {
  const every = withEveryTab(input);
  return every?.dataType === "outputs" && Array.isArray(every.data) ? every.data : [every];
}

/**
 * The place in *circles*, what each circle of *input* brings, of the one *name*
 * names, as `frameNamed` finds it among what they hold: the layer or raster of
 * that name, as a Data Pool hands on an Autark node's, else what the circle of
 * that number brings. An item that names its own output is known by its circle
 * alone, and of a node's several circles so is one named by another's number
 * (utils/autkInput `byTheirCircles`). -1 for none.
 */
function circleNamed(input: any, circles: readonly any[], name: string): number {
  const several = circlesIn(input);
  const inputs = circles.map((_, circle) => inputTableName(circle));
  const called = (item: any, circle: number) => item?.layerName && (several > 1 ? nameOnCircle(item.layerName, circle, several) : item.layerName);
  const tables = circles.map((item, circle) => (sandboxArtifactId(item) === null && called(item, circle)) || inputs[circle]);
  return tables.includes(name) ? tables.indexOf(name) : inputs.indexOf(name);
}

/**
 * The stored output *item* names by itself, when it is a table or a raster.
 * Null for one that must be read first, such as a tuple, and for one the
 * browser holds alone: a raster an Autark node made, or a table with no
 * artifact.
 */
function outputNamedBy(item: any): StoredOutput | null {
  if (!isOneOutput(item)) return null;
  // A Python node's raster a Data Pool hands on names its artifact and its place there.
  if (typeof item.artifact === "string" && item.artifact) {
    const part = Number.isInteger(item.part) ? item.part : null;
    return { fileName: item.artifact, part, ...namedByAnother(item.artifact, item) };
  }
  if (item.dataType === "raster" && item.data !== null && typeof item.data === "object") return null;
  const fileName = sandboxArtifactId(item);
  return fileName ? { fileName, part: null } : null;
}

/** The keys a document can read *frame* by as a table, among *frames*. */
const keysOf = (frame: GrammarFrame, frames: readonly GrammarFrame[]): string[] =>
  namesOf(frame, frames).map((name) => autkTableKey(frame.workspace, name));

/** The one of *frames* that *name* names: the table of that name, else the named layer that is all its input brings, else the one a Map Editor's map shows by it. */
function frameNamed(frames: readonly GrammarFrame[], name: string): GrammarFrame | undefined {
  return frames.find((frame) => autkTableName(frame) === name)
    ?? frames.find((frame) => frame.name && isAllItsInputBrings(frame, frames) && inputTableName(frame.circle) === name)
    ?? frames.find((frame) => frame.mapEditor?.name === name)
    ?? frames.find((frame) => frame.came?.includes(name));
}

/**
 * The input a map names to draw *frame* as map tiles, among *frames*, the
 * node's input as it was read. Null when no input's name says this one, as of
 * a named layer that is not all its input brings.
 */
export function mapTilesInputOf(frame: GrammarFrame, frames: readonly GrammarFrame[]): string | null {
  const name = frame.name ? inputTableName(frame.circle) : autkTableName(frame);
  return frameNamed(frames, name) === frame ? name : null;
}

/** The input names that name one of *frames*, in order, or the frames' own names when none does. None of no frames. */
function inputsAmong(frames: readonly GrammarFrame[]): string[] {
  const places = Math.max(-1, ...frames.flatMap(({ index, circle }) => [index, circle])) + 1;
  const inputs = Array.from({ length: places }, (_, at) => inputTableName(at)).filter((name) => frameNamed(frames, name));
  return inputs.length > 0 ? inputs : frames.map(autkTableName);
}

/** Why *name* is not drawn as map tiles: the browser holds it alone, a raster or a table, with no file on the server. */
function onlyInTheBrowser(name: string, raster: boolean): string {
  return raster
    ? `${name} cannot be drawn: it was made in the browser, so it has no file to draw as map tiles. `
      + `Draw it as a layer: "layerRefs": [{"dataRef": "${name}"}].`
    : `${name} cannot be drawn: it was handed on in the browser, so it has no file to draw as map tiles. `
      + "Connect the node that returns it to this one.";
}

/**
 * The stored output each input the maps of *spec* draw as map tiles names, or
 * why the document cannot be drawn: a map names an input the node does not
 * have, an input of several layers, or one with no file on the server. An
 * input that brought nothing is in neither. *read* reads the node's input,
 * and is asked only when a reference does not say what an input holds.
 */
export async function mapTiledOutputs(
  input: any,
  spec: any,
  read: (input: any) => Promise<GrammarInput>,
): Promise<{ outputs: Map<string, StoredOutput>; problem: string | null }> {
  const outputs = new Map<string, StoredOutput>();
  const names = [...new Set(autkMapTiles(spec).map((tiles) => tiles.input))];
  if (names.length === 0) return { outputs, problem: null };
  const circles = circlesOf(input);
  // One input that is no table and no raster holds them, by their places in it.
  const holdsThem = circles.length === 1 && !isOneOutput(circles[0]);
  let frames: GrammarFrame[] | null = holdsThem ? (await read(input)).frames : null;
  for (const name of names) {
    if (!holdsThem) {
      const circle = circleNamed(input, circles, name);
      if (circle < 0) return { outputs, problem: autkMapTilesProblem(spec, circles.map((_, at) => inputTableName(at))) };
      const named = outputNamedBy(circles[circle]);
      if (named) {
        outputs.set(name, named);
        continue;
      }
    }
    frames ??= (await read(input)).frames;
    const frame = frameNamed(frames, name);
    if (frame) {
      const stored = storedPlaceOf(frame);
      if (!stored) return { outputs, problem: onlyInTheBrowser(name, frame.dataType === "raster") };
      const { artifact: fileName, part = null, namedBy } = stored;
      outputs.set(name, { fileName, part, ...(namedBy ? { namedBy } : {}) });
      continue;
    }
    const layers = frames.filter(({ circle }) => inputTableName(circle) === name).map(autkTableName);
    if (layers.length > 0) {
      return {
        outputs,
        problem: `${name} cannot be drawn: it brings several layers (${layers.join(", ")}), and map tiles draw one image. `
          + "Return the one to draw by itself.",
      };
    }
    if (holdsThem) return { outputs, problem: autkMapTilesProblem(spec, inputsAmong(frames)) };
  }
  return { outputs, problem: null };
}

/** The tables of the node's input *spec* reads, by key: in a map, a plot or a pass, or in its data section. */
function tablesRead(spec: any): Set<string> {
  const own = new Set([...ownTableNames(spec), ...madeTables(spec)]);
  return new Set([...documentTableRefs(spec), ...sectionInputRefs(spec)].filter((table) => !own.has(table)));
}

/**
 * *input* without the tables and rasters *spec* only draws as map tiles: each
 * leaves its circle empty, so the others keep their names. *input* itself
 * when there is none to leave out, and null when nothing is left. A tuple, a
 * list or a dict is left whole: what it holds is known once it is read
 * (`mapTiledFrames`).
 */
export function withoutMapTiled(input: any, spec: any): any {
  const only = autkMapTilesOnly(spec);
  if (only.length === 0 || input === null || typeof input !== "object") return input;
  const circles = circlesOf(input);
  const tiled = new Set(only.map((name) => circleNamed(input, circles, name)));
  const kept = circles.map((item, circle) => (tiled.has(circle) && isOneOutput(item) ? null : item));
  if (kept.every((item, circle) => item === circles[circle])) return input;
  if (kept.every((item) => item === null)) return null;
  return ofAsManyCircles({ ...withEveryTab(input), data: kept }, input);
}

/**
 * Read with *read* what a draw of *spec* loads of *input*: all of it but what
 * the maps only draw as map tiles (`withoutMapTiled`), unless a table the
 * document names did not come so, as one named by the layer it holds. Then
 * the whole input is read, as for any other document.
 */
export async function readWithoutMapTiled(
  input: any,
  spec: any,
  read: (input: any) => Promise<GrammarInput>,
): Promise<GrammarInput> {
  const drawn = withoutMapTiled(input, spec);
  if (drawn === input) return read(input);
  const some: GrammarInput = drawn === null ? { frames: [] } : await read(drawn);
  const came = new Set(some.frames.flatMap((frame) => keysOf(frame, some.frames)));
  return [...tablesRead(spec)].every((table) => came.has(table)) ? some : read(input);
}

/**
 * How a node reads its input for a document it draws (`readWithoutMapTiled`).
 * *readAll* reads the whole input, and keeps it. What is left of it beside its
 * map tiles is read here, and kept while the input and the circles left out
 * stay the same, so a document drawn again with another color fetches nothing.
 */
export function readerForDraws(
  readAll: (input: any) => Promise<GrammarInput>,
): (input: any, spec: any) => Promise<GrammarInput> {
  let kept: { input: any; circles: string; read: Promise<GrammarInput> } | null = null;
  return (input, spec) => readWithoutMapTiled(input, spec, (some) => {
    if (some === input) return readAll(input);
    const circles = JSON.stringify(circlesOf(some).map((item) => item !== null));
    if (kept !== null && kept.input === input && kept.circles === circles) return kept.read;
    const made = { input, circles, read: readAutkCircles(some) };
    kept = made;
    // A failed read is not kept: the next draw tries again.
    made.read.catch(() => {
      if (kept === made) kept = null;
    });
    return made.read;
  });
}

/** Those of *frames*, a node's input as it was read, that *spec* only draws as map tiles: they are no tables of its run. */
export function mapTiledFrames(frames: readonly GrammarFrame[], spec: any): Set<GrammarFrame> {
  const only = autkMapTilesOnly(spec);
  if (only.length === 0) return new Set();
  const read = tablesRead(spec);
  const tiled = only.flatMap((name) => frameNamed(frames, name) ?? []);
  return new Set(tiled.filter((frame) => !keysOf(frame, frames).some((table) => read.has(table))));
}
