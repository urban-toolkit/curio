/**
 * A duration as a node's table shows it (utils/durationText). A pandas
 * `timedelta64[<unit>]` column reaches the page as whole counts of its unit,
 * and the envelope's `schema` names the column `timedelta64[<unit>]`. A table
 * reads each count in words: days, hours, minutes and seconds, the parts that
 * are zero left out, and the cell's tooltip names the count and its unit.
 */
import { durationCell, durationCountText, durationText, durationUnit } from "../../utils/durationText";

describe("durationUnit", () => {
  test.each([
    ["timedelta64[s]", "s"],
    ["timedelta64[ms]", "ms"],
    ["timedelta64[us]", "us"],
    ["timedelta64[ns]", "ns"],
  ])("%s counts in %s", (dtype, unit) => {
    expect(durationUnit(dtype)).toBe(unit);
  });

  test.each([["int64"], ["float64"], ["datetime64[us]"], ["timedelta64[D]"], ["timedelta64"], ["object"], [undefined]])(
    "%s holds no durations",
    (dtype) => {
      expect(durationUnit(dtype)).toBeNull();
    },
  );
});

describe("durationText", () => {
  test("25 minutes and 30 seconds read the same in every unit", () => {
    expect(durationText(1530, "s")).toBe("25 min 30 s");
    expect(durationText(1530000, "ms")).toBe("25 min 30 s");
    expect(durationText(1530000000, "us")).toBe("25 min 30 s");
    expect(durationText(1530000000000, "ns")).toBe("25 min 30 s");
  });

  test("the parts that are zero are left out", () => {
    expect(durationText(3660000000, "us")).toBe("1 h 1 min");
    expect(durationText(3600, "s")).toBe("1 h");
    expect(durationText(60, "s")).toBe("1 min");
    expect(durationText(45, "s")).toBe("45 s");
    expect(durationText(3605, "s")).toBe("1 h 5 s");
  });

  test("days, largest part first", () => {
    expect(durationText(2 * 86400 + 3 * 3600, "s")).toBe("2 d 3 h");
    expect(durationText(86400, "s")).toBe("1 d");
    expect(durationText(86400 + 5, "s")).toBe("1 d 5 s");
    expect(durationText(86400 + 3600 + 60 + 1, "s")).toBe("1 d 1 h 1 min 1 s");
    expect(durationText(40 * 86400, "s")).toBe("40 d");
  });

  test("under a second, the largest of ms, µs and ns that is at least 1", () => {
    expect(durationText(250000, "us")).toBe("250 ms");
    expect(durationText(250, "ms")).toBe("250 ms");
    expect(durationText(1500, "us")).toBe("1.5 ms");
    expect(durationText(999, "us")).toBe("999 µs");
    expect(durationText(1, "us")).toBe("1 µs");
    expect(durationText(1500, "ns")).toBe("1.5 µs");
    expect(durationText(250, "ns")).toBe("250 ns");
    expect(durationText(1, "ns")).toBe("1 ns");
    // Three decimals at most, the last one rounded.
    expect(durationText(1234567, "ns")).toBe("1.235 ms");
    // A span that rounds to a whole second reads as one.
    expect(durationText(999999999, "ns")).toBe("1 s");
  });

  test("a fraction beside whole seconds: seconds with up to 3 decimals, trailing zeros trimmed", () => {
    expect(durationText(1500, "ms")).toBe("1.5 s");
    expect(durationText(1001, "ms")).toBe("1.001 s");
    expect(durationText(61500, "ms")).toBe("1 min 1.5 s");
    expect(durationText(1234567, "us")).toBe("1.235 s");
    expect(durationText(1000001, "us")).toBe("1 s");
    // Rounded to the millisecond, a minute carries into its part.
    expect(durationText(59999600, "us")).toBe("1 min");
  });

  test("zero is 0 s", () => {
    expect(durationText(0, "s")).toBe("0 s");
    expect(durationText(0, "us")).toBe("0 s");
    expect(durationText(-0, "ns")).toBe("0 s");
  });

  test("a negative span reads with a leading minus", () => {
    expect(durationText(-1530000000, "us")).toBe("-25 min 30 s");
    expect(durationText(-250000, "us")).toBe("-250 ms");
    expect(durationText(-(2 * 86400 + 3 * 3600), "s")).toBe("-2 d 3 h");
  });
});

describe("durationCountText", () => {
  test("the count and its unit in words", () => {
    expect(durationCountText(1530000000, "us")).toBe("1530000000 microseconds");
    expect(durationCountText(1530000, "ms")).toBe("1530000 milliseconds");
    expect(durationCountText(1530000000000, "ns")).toBe("1530000000000 nanoseconds");
    expect(durationCountText(1530, "s")).toBe("1530 seconds");
    expect(durationCountText(-1530000000, "us")).toBe("-1530000000 microseconds");
    expect(durationCountText(0, "s")).toBe("0 seconds");
  });

  test("one of a unit is singular", () => {
    expect(durationCountText(1, "s")).toBe("1 second");
    expect(durationCountText(1, "us")).toBe("1 microsecond");
    expect(durationCountText(-1, "ms")).toBe("-1 millisecond");
  });
});

describe("durationCell", () => {
  test("a count in a duration column: its words, and the count in its tooltip", () => {
    expect(durationCell(1530000000, "timedelta64[us]")).toEqual({
      text: "25 min 30 s",
      tooltip: "1530000000 microseconds",
    });
    expect(durationCell(3660000000, "timedelta64[us]")).toEqual({
      text: "1 h 1 min",
      tooltip: "3660000000 microseconds",
    });
  });

  test("the same count in an int64 column, or a column of no dtype, is no duration", () => {
    expect(durationCell(1530000000, "int64")).toBeNull();
    expect(durationCell(1530000000, undefined)).toBeNull();
  });

  test("null stays the table's own: a missing value is no duration", () => {
    expect(durationCell(null, "timedelta64[us]")).toBeNull();
    expect(durationCell(undefined, "timedelta64[us]")).toBeNull();
  });

  test("a value that is not a finite number is no duration", () => {
    expect(durationCell("0 days 00:25:30", "timedelta64[us]")).toBeNull();
    expect(durationCell(Number.NaN, "timedelta64[us]")).toBeNull();
    expect(durationCell(Number.POSITIVE_INFINITY, "timedelta64[us]")).toBeNull();
  });
});
