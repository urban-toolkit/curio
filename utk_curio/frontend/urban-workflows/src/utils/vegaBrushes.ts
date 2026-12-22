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

type Signal = { name: string; init?: unknown; on?: { events?: any; update?: unknown }[] };

/** The data of a brush on one axis, as vega-lite reads it off its pixels: the pixels' signal, then the axis' scale. */
const DATA_UPDATE = /^(\w+)\[0\] === \1\[1\] \? null : invert\(("(?:[^"\\]|\\.)*"), \1\)$/;
/** What vega-lite moves the pixels of a brush to when an axis of categories moves: off the chart. */
const TAKEN_OFF = "[0, 0]";
/** How far a brush reaches past a category with no width of its own when the axis shows no other, in pixels. */
const LONE_POINT_REACH = 10;

/** The pixels an axis gave a brush, to start with or as it moved. A gesture always makes new ones. */
const givenByAxis = new WeakSet<object>();

function byAxis<Pixels extends object>(pixels: Pixels): Pixels {
  givenByAxis.add(pixels);
  return pixels;
}

/** Whether a gesture set *pixels*, rather than the brush's axis. */
const brushedByHand = (pixels: any): boolean => !givenByAxis.has(pixels);

/**
 * The pixels of a brush its axis moves *at*, or its *pixels* when they are
 * there already: vega goes on only with a new value. They run the way they
 * did, whichever way *at* runs: a drag that goes on moves the second, and
 * starts from the first.
 */
function movedTo(pixels: any, at: [number, number]): unknown {
  const [low, high] = at[0] > at[1] ? [at[1], at[0]] : at;
  const [from, to] = pixels?.[0] > pixels?.[1] ? [high, low] : [low, high];
  return Object.is(pixels?.[0], from) && Object.is(pixels?.[1], to) ? pixels : byAxis([from, to]);
}

/**
 * Where a brush over the numbers or dates *held* is: where it is, while its
 * *pixels* cover (*under*) just those, as a linked selection that only flags
 * the rows leaves them; else over them, *at*.
 */
function brushAt(pixels: any, held: unknown[], under: unknown[] | undefined, at: [number, number]): unknown {
  const covers = under !== undefined && [0, 1].every((end) => Number(under[end]) === Number(held[end]));
  return covers ? pixels : movedTo(pixels, at);
}

const keyOf = (category: unknown) => (category instanceof Date ? category.getTime() : category);

/** The places among *shown*, an axis' categories in order, of those a brush holds. */
function placesHeld(held: unknown, shown: unknown[]): number[] {
  const wanted = new Set(Array.isArray(held) ? held.map(keyOf) : []);
  return shown.flatMap((category, place) => (wanted.has(keyOf(category)) ? [place] : []));
}

/** The categories a chart's spec starts a brush with: its ends, which vega-lite draws it between while it holds them alone. */
const startsWith = new WeakSet<object>();

function brushStart<Categories extends object>(categories: Categories): Categories {
  startsWith.add(categories);
  return categories;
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
 * by side; else nowhere, holding them still, until they are side by side again.
 * One its spec starts covers all from its first category to its last. *first*
 * and *second* are where the axis' first two categories start, and *width* is
 * how wide each is.
 */
function brushOnBands(
  pixels: any, held: unknown[], shown: unknown[], under: unknown[] | undefined,
  first: number, second: number | undefined, width: number,
): unknown {
  const places = placesHeld(held, shown);
  const [from, to] = [places[0], places[places.length - 1]];
  const covered = startsWith.has(held) ? to - from + 1 : places.length;
  if (places.length === 0 || (under?.length === covered && placesHeld(held, under).length === places.length)) {
    return pixels;
  }
  if (to - from + 1 !== covered) return movedTo(pixels, [0, 0]);
  const step = second === undefined ? 0 : second - first;
  const reach = width > 0 ? 0 : Math.abs(step) / 3 || LONE_POINT_REACH;
  const starts = [first + from * step, first + to * step];
  return movedTo(pixels, [Math.min(...starts) - reach, Math.max(...starts) + width + reach]);
}

/** The signals of each group of a compiled chart that has any: the chart's own, and those of its views and facets. */
function signalScopes(group: any): Signal[][] {
  const own: Signal[][] = Array.isArray(group?.signals) ? [group.signals] : [];
  const marks: any[] = Array.isArray(group?.marks) ? group.marks : [];
  return [...own, ...marks.flatMap(signalScopes)];
}

const updateOn = (signal: Signal, source: string) => signal.on?.find((on) => on.events?.signal === source);

/** The signal that says a chart's brushes follow their axes. Turned on again, it moves each over its data (`putBack`). */
const FOLLOW = "curio_brushes_follow";

/** What a chart knows of the brushes that stay on their data in it. */
export interface HeldBrushes {
  /** Whether the brush of the select *name* was just taken off by its axis. Said once. */
  tookOff: (name: string) => boolean;
  /** The signals that hold the brushes' data. */
  data: ReadonlySet<string>;
  /** The signals that hold the brushes' pixels. */
  pixels: ReadonlySet<string>;
  /**
   * Gives *view*, built anew, the selections *state*, then puts each brush over
   * its data, or takes it off, as its axis would. Only then: the run that gives
   * them can move the axes of a chart that fits its node, and vega lets no
   * select change its store in that run, so a brush taken off would stay in it.
   */
  putBack: (view: any, state: { signals?: Record<string, unknown> }) => Promise<unknown>;
}

let charts = 0;

/**
 * Makes the brushes of the compiled chart *spec* stay on their data while
 * their axes move, in place. A brush in another form than vega-lite gives one
 * on its axes (one over a map, or one that zooms its axes) is left as it is.
 */
export function holdBrushes(vega: any, spec: any): HeldBrushes {
  const chart = ++charts;
  const data = new Set<string>();
  const pixels = new Set<string>();
  for (const signals of signalScopes(spec)) {
    for (const trigger of signals.filter((signal) => signal.name?.endsWith("_scale_trigger") && signal.on?.length === 1)) {
      // Each axis of the brush: its pixels, how they move, its data, how it is read, and the axis' scale.
      const axes = signals.flatMap((signal) => {
        const move = updateOn(signal, trigger.name);
        if (!move) return [];
        for (const other of signals) {
          const read = updateOn(other, signal.name);
          const [, , scale] = DATA_UPDATE.exec(String(read?.update)) ?? [];
          if (read && scale) return [{ at: signal.name, start: signal, move, held: other.name, holds: other, read, scale }];
        }
        return [null];
      });
      if (axes.length === 0 || axes.includes(null)) continue;
      const brush = JSON.stringify(`${chart} ${trigger.name.slice(0, -"_scale_trigger".length)}`);
      const gone = axes.flatMap((axis) => (axis!.move.update === TAKEN_OFF ? [`curioBrushGone(${axis!.held}, domain(${axis!.scale}), ${brush})`] : []));
      trigger.on = [{ events: [trigger.on![0].events, { signal: FOLLOW }].flat(), update: "{}" }];
      for (const { at, start, move, held, holds, read, scale } of axes as NonNullable<(typeof axes)[number]>[]) {
        const covered = `${at}, ${held}, ${move.update === TAKEN_OFF ? `domain(${scale}), ` : ""}invert(${scale}, ${at})`;
        const there = move.update === TAKEN_OFF
          ? `curioBrushOnBands(${covered}, scale(${scale}, domain(${scale})[0]), scale(${scale}, domain(${scale})[1]), bandwidth(${scale}))`
          : `curioBrushAt(${covered}, ${move.update})`;
        if (start.init) start.init = `curioBrushByAxis(${start.init})`;
        if (holds.init) holds.init = `curioBrushStart(${holds.init})`;
        move.update = `!${FOLLOW} || !isArray(${held}) ? ${at} : ${[...gone, "false"].join(" || ")} ? ${TAKEN_OFF} : ${there}`;
        read.events = { signal: `${at}_by_hand` };
        signals.push({ name: `${at}_by_hand`, on: [{ events: { signal: at }, update: `curioBrushedByHand(${at}) ? ${at} : ${at}_by_hand` }] });
        data.add(held);
        pixels.add(at);
      }
    }
  }
  if (pixels.size > 0) {
    spec.signals = [...(spec.signals ?? []), { name: FOLLOW, value: true }];
    vega.expressionFunction("curioBrushByAxis", byAxis);
    vega.expressionFunction("curioBrushStart", brushStart);
    vega.expressionFunction("curioBrushAt", brushAt);
    vega.expressionFunction("curioBrushGone", brushGone);
    vega.expressionFunction("curioBrushOnBands", brushOnBands);
    vega.expressionFunction("curioBrushedByHand", brushedByHand);
  }
  return {
    tookOff: (name) => takenOff.delete(`${chart} ${name}`),
    data,
    pixels,
    putBack: async (view, state) => {
      if (pixels.size === 0) return view.setState(state).runAsync();
      await view.setState({ ...state, signals: { ...state.signals, [FOLLOW]: false } }).runAsync();
      return view.signal(FOLLOW, true).runAsync();
    },
  };
}
