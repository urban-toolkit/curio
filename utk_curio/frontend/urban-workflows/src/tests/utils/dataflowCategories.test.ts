/**
 * The Projects rail's arithmetic: which values a dataflow has in each section,
 * how the sections combine, and what the counts say.
 */
import {
  addHandCategory,
  allCategoryValues,
  facetEntries,
  facetValues,
  knownValues,
  matchesSelection,
  removeHandCategory,
  type DataflowCategories,
  type DataflowOwner,
} from "../../utils/dataflowCategories";

const item = (categories: DataflowCategories, owner?: DataflowOwner) => ({ categories, owner });

const USE_CASE = item({
  source: "use_case",
  auto: { tags: ["Autark", "Vega-Lite"], data_type: ["Rasters"] },
  hand: { city: ["Milan"], topic: ["Heat and climate"], complexity: ["Advanced"] },
}, "curio");
const TEST = item({ source: "test", auto: { tags: ["Autark"] }, hand: { complexity: ["Beginner"] } }, "curio");
const MINE = item({ source: null, auto: { tags: ["Pandas"] }, hand: { tags: ["autark", "Flood"] } }, "you");
const ALL = [USE_CASE, TEST, MINE];

describe("facetValues", () => {
  test("source is labelled, and the account's own have none", () => {
    expect(facetValues(USE_CASE.categories, "source")).toEqual(["Use cases"]);
    expect(facetValues(MINE.categories, "source")).toEqual([]);
  });

  test("tags join the automatic and the hand-set ones, once each", () => {
    // "autark" by hand is the same tag as the automatic "Autark".
    expect(facetValues(MINE.categories, "tags")).toEqual(["Pandas", "autark", "Flood"]);
    expect(facetValues({ auto: { tags: ["Autark"] }, hand: { tags: ["autark"] } }, "tags")).toEqual([
      "Autark",
    ]);
  });

  test("a response without categories has none", () => {
    expect(facetValues(undefined, "tags")).toEqual([]);
    expect(facetValues(undefined, "source")).toEqual([]);
  });

  test("search sees every label", () => {
    expect(allCategoryValues(USE_CASE.categories)).toEqual(
      expect.arrayContaining(["Use cases", "Autark", "Rasters", "Milan", "Advanced"]),
    );
  });
});

describe("whose a dataflow is", () => {
  test("is what the server says, never read off its source", () => {
    expect(matchesSelection(USE_CASE, { owner: "curio" })).toBe(true);
    expect(matchesSelection(USE_CASE, { owner: "you" })).toBe(false);
    expect(matchesSelection(MINE, { owner: "you" })).toBe(true);
    expect(matchesSelection(MINE, { owner: "curio" })).toBe(false);
    // A dataflow of the account's own that names a source is still its own.
    expect(matchesSelection(item({ source: "example" }, "you"), { owner: "you" })).toBe(true);
    expect(matchesSelection(item({ source: null }, "curio"), { owner: "curio" })).toBe(true);
  });

  test("is the account's in an answer that names no owner", () => {
    expect(matchesSelection(item({ source: "example" }), { owner: "you" })).toBe(true);
    expect(matchesSelection({}, { owner: "you" })).toBe(true);
  });

  test("counts Curio's before the account's, however many each has, and follows the other sections", () => {
    expect(facetEntries(ALL, "owner", {})).toEqual([
      { value: "curio", count: 2 },
      { value: "you", count: 1 },
    ]);
    expect(facetEntries([MINE, MINE, MINE, TEST], "owner", {}).map((e) => e.value)).toEqual(["curio", "you"]);
    expect(facetEntries(ALL, "owner", { source: "Tests", owner: "you" })).toEqual([{ value: "curio", count: 1 }]);
  });
});

describe("selection", () => {
  test("sections combine", () => {
    expect(matchesSelection(USE_CASE, { tags: "Autark", city: "Milan" })).toBe(true);
    expect(matchesSelection(TEST, { tags: "Autark", city: "Milan" })).toBe(false);
    expect(matchesSelection(USE_CASE, { tags: "Autark", owner: "you" })).toBe(false);
  });

  test("counts follow the other sections, not their own", () => {
    const selection = { source: "Tests" };
    expect(facetEntries(ALL, "tags", selection)).toEqual([{ value: "Autark", count: 1 }]);
    // Its own section still lists the others, with what clicking would give.
    expect(facetEntries(ALL, "source", selection)).toEqual([
      { value: "Use cases", count: 1 },
      { value: "Tests", count: 1 },
    ]);
  });

  test("tags sort by count; complexity keeps its level order", () => {
    expect(facetEntries(ALL, "tags", {})[0]).toEqual({ value: "Autark", count: 2 });
    expect(facetEntries(ALL, "complexity", {}).map((e) => e.value)).toEqual([
      "Beginner",
      "Advanced",
    ]);
  });
});

describe("editing", () => {
  test("adding trims, skips a duplicate, and complexity keeps one value", () => {
    let hand = addHandCategory({}, "topic", "  Heat   and climate ");
    hand = addHandCategory(hand, "topic", "heat and climate");
    expect(hand).toEqual({ topic: ["Heat and climate"] });
    hand = addHandCategory(hand, "complexity", "Beginner");
    hand = addHandCategory(hand, "complexity", "Advanced");
    expect(hand.complexity).toEqual(["Advanced"]);
  });

  test("removing the last value drops the section", () => {
    expect(removeHandCategory({ city: ["Milan"], topic: ["Greenery"] }, "city", "Milan")).toEqual({
      topic: ["Greenery"],
    });
  });

  test("suggestions come from the account's dataflows; complexity always offers the levels", () => {
    expect(knownValues(ALL, "tags")).toEqual(["Autark", "Flood", "Pandas", "Vega-Lite"]);
    expect(knownValues([], "complexity")).toEqual(["Beginner", "Intermediate", "Advanced"]);
  });
});
