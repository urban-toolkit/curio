/** What a node's summary says of it: its first settings, what it gives, and what a loader loads. */
import { givesFact, loadedByNode, loadedFacts, settingFacts } from "../../utils/nodeFacts";

const widget = (name: string, type: string, value: unknown, options?: object, label?: string) =>
  ({ name, type, default: value, ...(options ? { options } : {}), ...(label ? { label } : {}) });

describe("a node's settings", () => {
  test.each([
    ["a number with its units", widget("area", "number", 500, { units: "m²" }, "Minimum area"), "Minimum area: 500 m²"],
    ["a share", widget("share", "slider", 20, { min: 0, max: 100, units: "%" }, "Share"), "Share: 20%"],
    ["zero, which is a value", widget("offset", "number", 0), "offset: 0"],
    ["a choice", widget("by", "choice", "Mean", { choices: ["Mean", "Sum"] }, "By"), "By: Mean"],
    ["a checkbox left off", widget("fill", "checkbox", false, undefined, "Fill gaps"), "Fill gaps: Off"],
    ["a range", widget("hours", "range", [7, 9], { min: 0, max: 24 }, "Hours"), "Hours: 7 to 9"],
    ["a place", widget("at", "location", { lat: 41.88, lon: -87.63 }, undefined, "From"), "From: 41.88, -87.63"],
  ])("%s", (_what, one, line) => {
    expect(settingFacts([one])).toEqual([line]);
  });

  test("the first two that hold a value, a dataset, a file and an empty one left out", () => {
    expect(settingFacts([
      widget("data", "dataset", "data.x.parks"),
      widget("note", "text", ""),
      widget("a", "number", 1),
      widget("b", "number", 2),
      widget("c", "number", 3),
    ])).toEqual(["a: 1", "b: 2"]);
    expect(settingFacts(undefined)).toEqual([]);
  });
});

test.each([
  ["geodataframe", "Gives a geo table"],
  ["dict", "Gives JSON"],
  ["outputs", null],
  [undefined, null],
])("a result of type %s says %s", (type, says) => {
  expect(givesFact(type)).toBe(says);
});

describe("what a loader loads", () => {
  const BOX_CODE = "data = curio_load_data([!! data !!])\nreturn data";
  const none = { dataset: () => undefined };

  test("the dataset its Data box holds, by its title and format in the catalog", () => {
    const loaded = loadedByNode({ widgets: [widget("data", "dataset", "data.x.parks")] }, BOX_CODE, {
      dataset: (id) => (id === "data.x.parks" ? { title: "Chicago parks", format: "geojson" } : undefined),
    });
    expect(loaded.dataType).toBe("geojson");
    expect(loadedFacts(loaded)).toEqual(["Chicago parks", "Data Catalog"]);
  });

  test("as the node keeps it, while the catalog has not said", () => {
    const loaded = loadedByNode({
      widgets: [widget("data", "dataset", "data.x.parks")],
      datasetWidgets: { data: { id: "data.x.parks", title: "Chicago parks", format: "csv", refs: [] } },
    }, BOX_CODE, none);
    expect(loaded.dataType).toBe("csv");
    expect(loadedFacts(loaded)[0]).toBe("Chicago parks");
  });

  test("nothing yet, when the box is empty", () => {
    const loaded = loadedByNode({ widgets: [widget("data", "dataset", "")] }, BOX_CODE, none);
    expect(loaded.dataType).toBe("unknown");
    expect(loadedFacts(loaded)).toEqual(["No data chosen"]);
  });

  test("what its code reads, when that reads no box, and its last result's type when neither says", () => {
    expect(loadedFacts(loadedByNode({}, 'return pd.read_csv("a/trips.csv")', none))).toEqual(["trips.csv", "File"]);
    const custom = loadedByNode({}, "return build()", { ...none, ran: "raster" });
    expect(custom.dataType).toBe("raster");
    expect(loadedFacts(custom)).toEqual(["Custom loader"]);
  });
});
