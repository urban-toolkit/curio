import React, { useEffect, useMemo, useRef } from "react";
import type { DurationBucket, SizeBucket } from "../../api/monitorApi";
import { formatBytes } from "../../utils/diagnosticsBundle";
import { reachVegaTooltips, vegaTooltipHandler } from "../../components/tooltip/vegaTooltip";
import { fontToken } from "../../styles/fontTokens";
import { CATEGORICAL } from "./chartColors";

const vega = require("vega");
const lite = require("vega-lite");

/**
 * The monitor page's charts: two histograms, and lines over time.
 *
 * The histograms are single-series distributions over fixed, ordered bins, so
 * they are drawn identically on purpose: the page should read as one system
 * rather than two charts that happen to sit near each other. `LinesOverTime`
 * draws any hourly history, one line per series, in the same ink.
 *
 * COLOUR. One hue, declared here as a module constant because vega-lite needs a
 * literal and no stylesheet references it. There is no legend: the title names
 * the series, and a legend for one series is furniture. Axis and label ink is
 * deliberately recessive so the bars carry the signal.
 *
 * NO DARK MODE. curioTokens.css declares a single `:root` and the app has no
 * theme toggle, so dark variants here would be unreachable code. This is a
 * decision, not an omission; revisit it when the app gains a theme.
 *
 * WHY NOT useVega. `src/hook/useVega.ts` is bound to the node runtime
 * (useProvenanceContext, useFlowContext, useToastContext, NodeEmptyState) and
 * cannot run off-canvas. This compiles the spec the same way
 * `adapters/vegaLiteAdapter.ts` does, which is the shared path underneath it.
 */
const SERIES = "#2a78d6";
const AXIS_INK = "#6B6B76";
const GRID_INK = "#E5E5E7";

function baseSpec(values: any[], xTitle: string, yTitle: string, xField: string) {
  return {
    $schema: "https://vega.github.io/schema/vega-lite/v5.json",
    data: { values },
    // A discrete axis: the bins are ordered categories, not a continuous
    // scale, so they must not be spaced by their numeric bounds.
    mark: { type: "bar", cornerRadiusEnd: 4, color: SERIES },
    encoding: {
      x: {
        field: xField,
        type: "ordinal",
        title: xTitle,
        sort: null,
        axis: { labelAngle: 0, labelColor: AXIS_INK, titleColor: AXIS_INK,
                domainColor: GRID_INK, tickColor: GRID_INK },
      },
      y: {
        field: "count",
        type: "quantitative",
        title: yTitle,
        axis: { labelColor: AXIS_INK, titleColor: AXIS_INK,
                gridColor: GRID_INK, domain: false, tickCount: 4 },
      },
      // A chart that does not respond to hover is a picture of a chart.
      tooltip: [
        { field: xField, type: "ordinal", title: xTitle },
        { field: "count", type: "quantitative", title: "count" },
      ],
    },
    config: {
      background: null,
      view: { stroke: null },
      font: fontToken("--curio-font-family"),
      bar: { discreteBandSize: { band: 0.85 } },
    },
  };
}

const VegaChart: React.FC<{ spec: any; height: number; label: string }> = ({
  spec,
  height,
  label,
}) => {
  const host = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const element = host.current;
    if (!element) return;
    let view: any;
    try {
      const compiled = lite.compile({ ...spec, width: "container", height }).spec;
      view = new vega.View(vega.parse(compiled), {
        renderer: "svg",
        container: element,
        hover: true,
        // A bar's tooltip in the Curio tooltip, not the browser's title.
        tooltip: vegaTooltipHandler,
      });
      // And the nearest bar's, as the node's charts reach it.
      reachVegaTooltips(view);
      void view.runAsync();
    } catch {
      // A chart that cannot render must not take the page down with it; the
      // numbers it summarises are all on screen as tiles anyway.
      return undefined;
    }
    return () => {
      try {
        view?.finalize();
      } catch {
        /* nothing useful to do on teardown */
      }
    };
  }, [spec, height]);

  // Vega makes the element it draws into a "graphics-document" named "Vega
  // visualization" (vega-view's initializeAria), so the chart's role and name
  // sit on a wrapper Vega never touches.
  return (
    <div aria-label={label} role="img" style={{ width: "100%" }}>
      <div ref={host} style={{ width: "100%" }} />
    </div>
  );
};

function durationBinLabel(bucket: DurationBucket, previous: number | null): string {
  if (bucket.leMs === null) return "> 30s";
  const upper = bucket.leMs >= 1000 ? `${bucket.leMs / 1000}s` : `${bucket.leMs}ms`;
  if (previous === null) return `≤ ${upper}`;
  const lower = previous >= 1000 ? `${previous / 1000}s` : `${previous}ms`;
  return `${lower} to ${upper}`;
}

export const DurationHistogram: React.FC<{ buckets: DurationBucket[] }> = ({
  buckets,
}) => {
  const values = buckets.map((bucket, i) => ({
    bin: durationBinLabel(bucket, i === 0 ? null : buckets[i - 1].leMs),
    count: bucket.count,
  }));
  return (
    <VegaChart
      spec={baseSpec(values, "execution time", "runs", "bin")}
      height={150}
      label="Distribution of node execution times"
    />
  );
};

export const StoreSizeHistogram: React.FC<{ buckets: SizeBucket[] }> = ({
  buckets,
}) => {
  const values = buckets.map((bucket, i) => ({
    bin:
      bucket.leBytes === null
        ? `> ${formatBytes(buckets[i - 1]?.leBytes ?? 0)}`
        : `≤ ${formatBytes(bucket.leBytes)}`,
    count: bucket.count,
  }));
  return (
    <VegaChart
      spec={baseSpec(values, "store size", "stores", "bin")}
      height={150}
      label="Distribution of user store sizes"
    />
  );
};

/** A moment marked across a chart of lines over time, such as a deploy. */
export interface TimeMark {
  /** When, in epoch milliseconds. */
  t: number;
  /** What its tooltip names it by, such as the version a deploy started. */
  label: string;
}

/** What `LinesOverTime` draws, and how. */
export interface LinesOverTimeOptions {
  /** One point per row: its time (epoch milliseconds), its value and its series. */
  rows: Record<string, unknown>[];
  timeField: string;
  valueField: string;
  /** The field whose values name the lines: one line per value. */
  seriesField: string;
  /** What the y axis and the tooltip call the value. */
  valueTitle: string;
  /** What the tooltip calls the series. */
  seriesTitle?: string;
  /** How the tooltip writes a point's time, in d3-time-format. */
  timeFormat?: string;
  /** The x axis from its first time to its last; the rows' own span when left out. */
  timeDomain?: [number, number];
  /**
   * The series in the legend's order with their colours; when left out, the
   * series in the rows' order with the palette's colours. A chart of more
   * series than the palette's eight passes its own, the rest folded into one.
   */
  colors?: { domain: string[]; range: string[] };
  /** A log y axis, which leaves out a value of 0 or less. */
  logY?: boolean;
  /** The series drawn dashed, as a limit is. */
  dashed?: string[];
  /** A dot on each point: a line of one point draws nothing else. */
  points?: boolean;
  /**
   * The values are durations in milliseconds: the axis and the tooltip
   * write each with two significant digits under a millisecond, as whole
   * milliseconds under a second and as seconds with one decimal above
   * (`durationText`, as `formatMs` does).
   */
  durations?: boolean;
  /**
   * Moments marked across the plot, each a thin dashed rule whose tooltip
   * gives its label under `markTitle` and its time: the deploys. Those
   * outside the time axis are left out.
   */
  marks?: TimeMark[];
  /** What a mark's tooltip calls its label. */
  markTitle?: string;
}

/** The field of each point that holds its duration as the tooltip writes it. */
export const DURATION_TEXT_FIELD = "durationText";

/**
 * Vega's expression for *value*, a duration in milliseconds, written as
 * `formatMs` (`utils/diagnosticsBundle.ts`) writes it: "0.43 ms", "850 ms",
 * "1.2 s".
 */
export function durationText(value: string): string {
  return (
    `(${value} < 1 ? format(${value}, '.2~r') + ' ms' : ` +
    `round(${value}) < 1000 ? format(round(${value}), 'd') + ' ms' : format(${value} / 1000, '.1f') + ' s')`
  );
}

/**
 * Each power of ten from the one at or below the least positive value to the
 * one at or above the greatest: a log axis's ticks. Left to itself, Vega
 * ticks every multiple in between when the axis spans fewer decades than its
 * tick count, and the grid fills with lines.
 */
export function powersOfTen(values: number[]): number[] {
  let least = Infinity;
  let most = -Infinity;
  for (const value of values) {
    if (value > 0) {
      least = Math.min(least, value);
      most = Math.max(most, value);
    }
  }
  if (!(least <= most)) return [];
  const out: number[] = [];
  for (let power = Math.floor(Math.log10(least)); power <= Math.ceil(Math.log10(most)); power += 1) {
    out.push(10 ** power);
  }
  return out;
}

const DAY_MS = 86_400_000;

/**
 * How the time axis labels a span of more than a day: the day and the hour.
 * Vega's own labels name the hour alone except at midnight, so a few days
 * ticked at 06 AM and 06 PM never say which day.
 */
export const DAYS_AXIS_FORMAT = "%b %-d, %H:%M";

/**
 * A tick for every 150 pixels of such an axis, room for a label of the day
 * and the hour: at Vega's own count of one tick per 40 pixels it hides most
 * of the labels and keeps a grid line for each.
 */
const DAYS_TICK_COUNT = { expr: "ceil(width / 150)" };

/** The time axis's first and last time: its domain when given, else the rows' times. */
function timeExtentOf(rows: Record<string, unknown>[], timeField: string,
                      timeDomain?: [number, number]): [number, number] | null {
  if (timeDomain) return timeDomain;
  let first = Infinity;
  let last = -Infinity;
  for (const row of rows) {
    const t = Number(row[timeField]);
    if (Number.isFinite(t)) {
      first = Math.min(first, t);
      last = Math.max(last, t);
    }
  }
  return first <= last ? [first, last] : null;
}

/** The marks' ink: the axes' grey, so a mark reads as a reference, not a series. */
const MARK_INK = AXIS_INK;

/**
 * The Vega-Lite spec of `LinesOverTime`: time on x, the value on y, a 2px
 * line per series, the legend under the plot, and a tooltip with the series,
 * the time and the value. Over more than a day, the time axis names each
 * label's day as well as its hour. A null value breaks its line there, as
 * Vega-Lite breaks a line at an invalid value. With marks within the time
 * axis, the lines are a layer and the marks a second one over them: a thin
 * dashed rule each, on the same time scale, with a tooltip of its own and no
 * legend.
 */
export function linesOverTimeSpec({
  rows,
  timeField,
  valueField,
  seriesField,
  valueTitle,
  seriesTitle = "series",
  timeFormat = "%b %-d, %H:%M",
  timeDomain,
  colors,
  logY = false,
  dashed = [],
  points = false,
  durations = false,
  marks = [],
  markTitle = "mark",
}: LinesOverTimeOptions) {
  const series = colors?.domain ?? [...new Set(rows.map((row) => String(row[seriesField])))];
  const range = colors?.range ?? CATEGORICAL.slice(0, series.length);
  // Vega thins an axis's values down to its tick count, so a log axis counts
  // every power of ten it ticks.
  const decades = logY ? powersOfTen(rows.map((row) => Number(row[valueField]))) : [];
  const extent = timeExtentOf(rows, timeField, timeDomain);
  const days = extent !== null && extent[1] - extent[0] > DAY_MS;
  // A mark past the axis would stretch it, or draw outside the plot.
  const shownMarks = extent === null ? [] : marks.filter((mark) => mark.t >= extent[0] && mark.t <= extent[1]);
  const ink = { labelColor: AXIS_INK, titleColor: AXIS_INK, domainColor: GRID_INK,
                tickColor: GRID_INK, gridColor: GRID_INK };
  const encoding: Record<string, unknown> = {
    x: {
      field: timeField,
      type: "temporal",
      title: null,
      axis: {
        ...ink, labelFlush: true,
        ...(days ? { format: DAYS_AXIS_FORMAT, tickCount: DAYS_TICK_COUNT } : {}),
      },
      ...(timeDomain ? { scale: { domain: timeDomain } } : {}),
    },
    y: {
      field: valueField,
      type: "quantitative",
      title: valueTitle,
      axis: {
        ...ink, domain: false, tickCount: 4,
        ...(durations ? { labelExpr: durationText("datum.value") } : { format: "~s" }),
        ...(logY ? { values: decades, tickCount: decades.length } : {}),
      },
      ...(logY ? { scale: { type: "log" } } : {}),
    },
    color: {
      field: seriesField,
      type: "nominal",
      title: null,
      scale: { domain: series, range },
      legend: { orient: "bottom", direction: "horizontal", columns: 2, labelLimit: 320,
                labelColor: AXIS_INK, symbolType: "stroke", symbolStrokeWidth: 2 },
    },
    tooltip: [
      { field: seriesField, type: "nominal", title: seriesTitle },
      { field: timeField, type: "temporal", title: "time", format: timeFormat },
      durations
        ? { field: DURATION_TEXT_FIELD, type: "nominal", title: valueTitle }
        : { field: valueField, type: "quantitative", title: valueTitle, format: "," },
    ],
  };
  if (dashed.length > 0) {
    // No legend of its own: Vega-Lite merges it into the colour's, on the same
    // field, whose symbols then draw the dash. A legend of null here conflicts
    // with the colour's in that merge, which Vega-Lite warns of in the console.
    encoding.strokeDash = {
      field: seriesField,
      type: "nominal",
      scale: { domain: series, range: series.map((name) => (dashed.includes(name) ? [6, 4] : [1, 0])) },
    };
  }
  const value = `datum[${JSON.stringify(valueField)}]`;
  const lines = {
    data: { values: rows },
    ...(durations
      ? { transform: [{ calculate: `isValid(${value}) ? ${durationText(value)} : ''`, as: DURATION_TEXT_FIELD }] }
      : {}),
    mark: {
      type: "line",
      strokeWidth: 2,
      strokeCap: "round",
      strokeJoin: "round",
      ...(points ? { point: { filled: true, size: 64 } } : {}),
    },
    encoding,
  };
  const config = { background: null, view: { stroke: null }, font: fontToken("--curio-font-family") };
  if (shownMarks.length === 0) {
    return { $schema: "https://vega.github.io/schema/vega-lite/v5.json", ...lines, config };
  }
  const markLayer = {
    data: { values: shownMarks },
    mark: { type: "rule", color: MARK_INK, strokeWidth: 1, strokeDash: [4, 4] },
    encoding: {
      // The lines' time axis, read from the mark's own time.
      x: { ...(encoding.x as Record<string, unknown>), field: "t" },
      tooltip: [
        { field: "label", type: "nominal", title: markTitle },
        { field: "t", type: "temporal", title: "time", format: timeFormat },
      ],
    },
  };
  return {
    $schema: "https://vega.github.io/schema/vega-lite/v5.json",
    layer: [lines, markLayer],
    config,
  };
}

/**
 * Lines over time, one per series: a history of the monitor's. Its tooltip,
 * and its marks', is the Curio one, as the histograms' is. Pass `rows`,
 * `colors`, `dashed` and `marks` that keep their identity while they hold the
 * same, or the chart is drawn again at each render.
 */
export const LinesOverTime: React.FC<LinesOverTimeOptions & { label: string; height?: number }> = ({
  label,
  height = 160,
  rows,
  timeField,
  valueField,
  seriesField,
  valueTitle,
  seriesTitle,
  timeFormat,
  timeDomain,
  colors,
  logY,
  dashed,
  points,
  durations,
  marks,
  markTitle,
}) => {
  const first = timeDomain?.[0];
  const last = timeDomain?.[1];
  const spec = useMemo(
    () =>
      linesOverTimeSpec({
        rows, timeField, valueField, seriesField, valueTitle, seriesTitle, timeFormat,
        timeDomain: first != null && last != null ? [first, last] : undefined,
        colors, logY, dashed, points, durations, marks, markTitle,
      }),
    [rows, timeField, valueField, seriesField, valueTitle, seriesTitle, timeFormat, first, last, colors, logY,
     dashed, points, durations, marks, markTitle]
  );
  return <VegaChart spec={spec} height={height} label={label} />;
};
