/**
 * A Vega-Lite brush that stays on its data while its axis moves (#1329).
 *
 * A compiled chart holds a brush twice for each axis: as the pixels it covers
 * (`brush_x`), which gestures set and its rectangle is drawn from, and as the
 * data under them (`brush_<field>`), which it reads off the pixels at every
 * change of them and builds the selection from. When the axis moves, because
 * the chart was resized, new rows came or a linked selection filters its rows,
 * vega-lite moves the pixels to where the data is now and reads the data back
 * off them: the chart says a selection again that nobody made again. On an
 * axis of categories it takes the brush off instead.
 *
 * Here the pixels move to where the data is on an axis of categories too, and
 * the data is read off the pixels only when a gesture set them. An axis that
 * shows other categories, and none of the brush's, takes the brush off.
 */

type Signal = { name: string; on?: { events?: any; update?: unknown }[] };

/** The data of a brush on one axis, as vega-lite reads it off its pixels: the pixels' signal, then the axis' scale. */
const DATA_UPDATE = /^(\w+)\[0\] === \1\[1\] \? null : invert\(("(?:[^"\\]|\\.)*"), \1\)$/;
/** What vega-lite moves the pixels of a brush to when an axis of categories moves: off the chart. */
const TAKEN_OFF = "[0, 0]";
/** How far a brush reaches past a category with no width of its own when the axis shows no other, in pixels. */
const LONE_POINT_REACH = 10;

/** The pixels an axis gave a brush as it moved. A gesture always makes new ones. */
const movedByAxis = new WeakSet<object>();

/** *at*, where a brush is on its axis now, or its *pixels* when they are there already: vega goes on only with a new value. */
function brushAt(pixels: any, at: [number, number]): unknown {
  const there = Object.is(pixels?.[0], at[0]) && Object.is(pixels?.[1], at[1]) ? pixels : at;
  movedByAxis.add(there);
  return there;
}

/** Whether a gesture set *pixels*, rather than the brush's axis. */
const brushedByHand = (pixels: any): boolean => !movedByAxis.has(pixels);

const keyOf = (category: unknown) => (category instanceof Date ? category.getTime() : category);

/** The places among *shown*, an axis' categories in order, of those a brush holds. */
function placesHeld(held: unknown, shown: unknown[]): number[] {
  const wanted = new Set(Array.isArray(held) ? held.map(keyOf) : []);
  return shown.flatMap((category, place) => (wanted.has(keyOf(category)) ? [place] : []));
}

/** The brushes their axes took off, each as its chart and its name, until its chart asks (`tookOff`). */
const takenOff = new Set<string>();

/** Whether the axis of categories *shown* shows none of those the brush *brush* holds, which takes it off. */
function brushGone(held: unknown, shown: unknown[], brush: string): boolean {
  const gone = Array.isArray(held) && shown.length > 0 && placesHeld(held, shown).length === 0;
  if (gone) takenOff.add(brush);
  return gone;
}

/**
 * Where a brush over the categories *held* is on an axis that shows *shown*:
 * where it is, while its *pixels* cover (*under*) just those of them the axis
 * shows, or the axis shows nothing at all; else over them, while they are side
 * by side; else nowhere, holding them still, until they are side by side
 * again. *first* and *second* are where the axis' first two categories start,
 * and *width* is how wide each is.
 */
function brushOnBands(
  pixels: any, held: unknown[], shown: unknown[], under: unknown[] | undefined,
  first: number, second: number | undefined, width: number,
): unknown {
  const places = placesHeld(held, shown);
  if (places.length === 0 || (under?.length === places.length && placesHeld(held, under).length === places.length)) {
    return brushAt(pixels, pixels);
  }
  const [from, to] = [places[0], places[places.length - 1]];
  if (to - from + 1 !== places.length) return brushAt(pixels, [0, 0]);
  const step = second === undefined ? 0 : second - first;
  const reach = width > 0 ? 0 : Math.abs(step) / 3 || LONE_POINT_REACH;
  const starts = [first + from * step, first + to * step];
  return brushAt(pixels, [Math.min(...starts) - reach, Math.max(...starts) + width + reach]);
}

/** The signals of each group of a compiled chart that has any: the chart's own, and those of its views and facets. */
function signalScopes(group: any): Signal[][] {
  const own: Signal[][] = Array.isArray(group?.signals) ? [group.signals] : [];
  const marks: any[] = Array.isArray(group?.marks) ? group.marks : [];
  return [...own, ...marks.flatMap(signalScopes)];
}

const updateOn = (signal: Signal, source: string) => signal.on?.find((on) => on.events?.signal === source);

/** What a chart knows of the brushes that stay on their data in it. */
export interface HeldBrushes {
  /** Whether the brush of the select *name* was just taken off by its axis. Said once. */
  tookOff: (name: string) => boolean;
  /** The signals a view built anew draws the brushes from: their data, and what puts their pixels over it. */
  drawnFrom: ReadonlySet<string>;
  /** The signals that hold the brushes' pixels. */
  pixels: ReadonlySet<string>;
}

let charts = 0;

/**
 * Makes the brushes of the compiled chart *spec* stay on their data while
 * their axes move, in place. A brush in another form than vega-lite gives one
 * on its axes (one over a map, or one that zooms its axes) is left as it is.
 */
export function holdBrushes(vega: any, spec: unknown): HeldBrushes {
  const chart = ++charts;
  const drawnFrom = new Set<string>();
  const pixels = new Set<string>();
  for (const signals of signalScopes(spec)) {
    for (const trigger of signals.filter((signal) => signal.name?.endsWith("_scale_trigger") && signal.on?.length === 1)) {
      // Each axis of the brush: its pixels, how they move, its data, how it is read, and the axis' scale.
      const axes = signals.flatMap((signal) => {
        const move = updateOn(signal, trigger.name);
        if (!move) return [];
        for (const data of signals) {
          const read = updateOn(data, signal.name);
          const [, , scale] = DATA_UPDATE.exec(String(read?.update)) ?? [];
          if (read && scale) return [{ at: signal.name, move, held: data.name, read, scale }];
        }
        return [null];
      });
      if (axes.length === 0 || axes.includes(null)) continue;
      const brush = JSON.stringify(`${chart} ${trigger.name.slice(0, -"_scale_trigger".length)}`);
      const gone = axes.flatMap((axis) => (axis!.move.update === TAKEN_OFF ? [`curioBrushGone(${axis!.held}, domain(${axis!.scale}), ${brush})`] : []));
      trigger.on![0].update = "{}";
      drawnFrom.add(trigger.name);
      for (const { at, move, held, read, scale } of axes as NonNullable<(typeof axes)[number]>[]) {
        const there = move.update === TAKEN_OFF
          ? `curioBrushOnBands(${at}, ${held}, domain(${scale}), invert(${scale}, ${at}), scale(${scale}, domain(${scale})[0]), scale(${scale}, domain(${scale})[1]), bandwidth(${scale}))`
          : `curioBrushAt(${at}, ${move.update})`;
        move.update = `!isArray(${held}) ? ${at} : ${[...gone, "false"].join(" || ")} ? ${TAKEN_OFF} : ${there}`;
        read.events = { signal: `${at}_by_hand` };
        signals.push({ name: `${at}_by_hand`, on: [{ events: { signal: at }, update: `curioBrushedByHand(${at}) ? ${at} : ${at}_by_hand` }] });
        drawnFrom.add(held);
        pixels.add(at);
      }
    }
  }
  if (pixels.size > 0) {
    vega.expressionFunction("curioBrushAt", brushAt);
    vega.expressionFunction("curioBrushGone", brushGone);
    vega.expressionFunction("curioBrushOnBands", brushOnBands);
    vega.expressionFunction("curioBrushedByHand", brushedByHand);
  }
  return { tookOff: (name) => takenOff.delete(`${chart} ${name}`), drawnFrom, pixels };
}
