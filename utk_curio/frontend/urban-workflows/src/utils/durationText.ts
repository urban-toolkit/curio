/**
 * A duration as a node's table shows it.
 *
 * A pandas `timedelta64[<unit>]` column reaches the page as whole counts of
 * its unit, which charts and the next node read as they are, and the
 * envelope's `schema` names the column `timedelta64[<unit>]`. Where a table
 * draws a cell of such a column, the cell reads in words (`durationText`) and
 * its tooltip names the count and its unit (`durationCountText`):
 * `durationCell` is what every table asks of a cell. The rows keep the count.
 */

/** The units a pandas duration counts in. */
export type DurationUnit = "s" | "ms" | "us" | "ns";

/** How many of each unit make a second. */
const PER_SECOND: Record<DurationUnit, number> = { s: 1, ms: 1e3, us: 1e6, ns: 1e9 };

/** Each unit in words: one, and any other count. */
const UNIT_WORDS: Record<DurationUnit, [string, string]> = {
  s: ["second", "seconds"],
  ms: ["millisecond", "milliseconds"],
  us: ["microsecond", "microseconds"],
  ns: ["nanosecond", "nanoseconds"],
};

const MS_PER_DAY = 86400000;
const MS_PER_HOUR = 3600000;
const MS_PER_MINUTE = 60000;

const DURATION_DTYPE = /^timedelta64\[(s|ms|us|ns)\]$/;

/** The unit a column of *dtype* counts in when it holds durations
 * (`timedelta64[us]` counts microseconds); null for any other dtype. */
export function durationUnit(dtype: string | undefined): DurationUnit | null {
  const match = typeof dtype === "string" ? DURATION_DTYPE.exec(dtype) : null;
  return match ? (match[1] as DurationUnit) : null;
}

/** *n* to the thousandth: written out, it has at most 3 decimals and no trailing zeros. */
const toThousandths = (n: number) => Math.round(n * 1000) / 1000;

/** A span under a second, *nanos* long, in the largest of ms, µs and ns that
 * is at least 1; null when it rounds to a whole second. */
function underASecond(nanos: number): string | null {
  if (nanos >= 1e6) {
    const ms = toThousandths(nanos / 1e6);
    return ms < 1000 ? `${ms} ms` : null;
  }
  if (nanos >= 1e3) {
    const us = toThousandths(nanos / 1e3);
    return us < 1000 ? `${us} µs` : "1 ms";
  }
  const ns = toThousandths(nanos);
  return ns < 1000 ? `${ns} ns` : "1 µs";
}

/**
 * *count* of *unit* in words: days, hours, minutes and seconds, largest
 * first, with the parts that are zero left out (`25 min 30 s`, `1 h 1 min`,
 * `2 d 3 h`), and the seconds to the millisecond (`1.5 s`). A span under a
 * second reads in the largest of ms, µs and ns that is at least 1 (`250 ms`).
 * Zero is `0 s`, and a negative count reads with a leading minus
 * (`-25 min 30 s`).
 */
export function durationText(count: number, unit: DurationUnit): string {
  if (!Number.isFinite(count)) return String(count);
  const size = Math.abs(count);
  if (size === 0) return "0 s";
  const sign = count < 0 ? "-" : "";
  const perSecond = PER_SECOND[unit];
  if (size < perSecond) {
    const short = underASecond((size * 1e9) / perSecond);
    if (short !== null) return sign + short;
  }
  const ms = Math.round((size * 1000) / perSecond);
  const parts: Array<[number, string]> = [
    [Math.floor(ms / MS_PER_DAY), "d"],
    [Math.floor((ms % MS_PER_DAY) / MS_PER_HOUR), "h"],
    [Math.floor((ms % MS_PER_HOUR) / MS_PER_MINUTE), "min"],
    [(ms % MS_PER_MINUTE) / 1000, "s"],
  ];
  return sign + parts.filter(([n]) => n !== 0).map(([n, name]) => `${n} ${name}`).join(" ");
}

/** *count* of *unit* as a duration cell's tooltip names it: the count it
 * stores and its unit in words (`1530000000 microseconds`, `1 second`). */
export function durationCountText(count: number, unit: DurationUnit): string {
  const [one, many] = UNIT_WORDS[unit];
  return `${count} ${Math.abs(count) === 1 ? one : many}`;
}

/** A duration cell as a table shows it: its words, and its tooltip. */
export interface DurationCell {
  text: string;
  tooltip: string;
}

/**
 * The cell of *value*, in a column of *dtype*, when the column holds
 * durations: the count in words, and the count with its unit as the cell's
 * tooltip. Null for any other cell, a missing value among them, which the
 * table shows as it shows any value.
 */
export function durationCell(value: unknown, dtype: string | undefined): DurationCell | null {
  const unit = durationUnit(dtype);
  if (unit === null || typeof value !== "number" || !Number.isFinite(value)) return null;
  return { text: durationText(value, unit), tooltip: durationCountText(value, unit) };
}
