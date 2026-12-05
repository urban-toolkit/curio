/**
 * The header above a node's code (#662): under Inputs, a tag per input, which
 * opens to every one of its columns, with no filter box; under Widgets, the
 * widget tags. Each tag drags or inserts its reference once its category is
 * open.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { ReferenceStrip } from "../../components/editing/widgets/WidgetTag";
import { INPUT_REF_MIME, WIDGET_REF_MIME } from "../../components/editing/widgets/monacoCodeReferences";
import type { InputScope } from "../../utils/references/codeReferences";
import { editorInputs } from "../../utils/references/inputScope";
import { declaredValue } from "../_support/cssRules";
import { openCategory } from "../_support/stripCategories";

function dragData() {
  const store = new Map<string, string>();
  return {
    store,
    dataTransfer: {
      setData: (type: string, value: string) => void store.set(type, value),
      effectAllowed: "",
    },
  };
}

const inputs: InputScope[] = [
  { slot: 0, label: "Roads", columns: ["length", "lanes"], dtypes: { length: "float64" } },
  { slot: 1, label: "Parcels" },
  { slot: 2, label: "Trees", columns: null },
];

describe("input tags", () => {
  test("one tag per input, dragging its reference", () => {
    const view = render(<ReferenceStrip widgets={[]} inputs={inputs} onInsert={jest.fn()} />);
    openCategory(view.container, "inputs");
    const tags = view.container.querySelectorAll("[data-input-tag]");
    expect(Array.from(tags).map((t) => t.textContent)).toEqual(["input_0", "input_1", "input_2"]);
    expect(tags[0].getAttribute("data-tooltip")).toMatch(/^From Roads\./);

    const drag = dragData();
    fireEvent.dragStart(tags[1], drag);
    expect(drag.store.get(INPUT_REF_MIME)).toBe("input_1");
    expect(drag.store.get("text/plain")).toBe("[!! input_1 !!]");
    expect(drag.store.has(WIDGET_REF_MIME)).toBe(false);
  });

  test("a click inserts the reference at the cursor", () => {
    const onInsert = jest.fn();
    const view = render(<ReferenceStrip widgets={[]} inputs={inputs} onInsert={onInsert} />);
    openCategory(view.container, "inputs");
    fireEvent.click(view.container.querySelector('[data-input-tag="0"]')!);
    expect(onInsert).toHaveBeenCalledWith("input_0");
  });

  test("opening an input lists its columns, which drag column references", () => {
    const onInsert = jest.fn();
    const view = render(<ReferenceStrip widgets={[]} inputs={inputs} onInsert={onInsert} />);
    openCategory(view.container, "inputs");
    fireEvent.click(screen.getByLabelText("Show the columns of input_0"));
    const columns = view.container.querySelectorAll('[data-input-columns="0"] [data-column-tag]');
    expect(Array.from(columns).map((c) => c.textContent)).toEqual(["length", "lanes"]);
    expect(columns[0].getAttribute("data-tooltip")).toMatch(/float64/);

    const drag = dragData();
    fireEvent.dragStart(columns[0], drag);
    expect(drag.store.get(INPUT_REF_MIME)).toBe("input_0.length");
    fireEvent.click(columns[1]);
    expect(onInsert).toHaveBeenCalledWith("input_0.lanes");
  });

  test("opening Inputs asks for the columns not read yet; an input with nothing yet says to run its node", () => {
    const onLoadColumns = jest.fn();
    const view = render(<ReferenceStrip widgets={[]} inputs={inputs} onInsert={jest.fn()} onLoadColumns={onLoadColumns} />);
    expect(onLoadColumns).not.toHaveBeenCalled();
    openCategory(view.container, "inputs");
    // Asked for as Inputs opens, before any list is.
    expect(onLoadColumns).toHaveBeenCalledWith(1);
    fireEvent.click(screen.getByLabelText("Show the columns of input_1"));
    expect(screen.getByText("Reading the columns...")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Show the columns of input_2"));
    expect(screen.getByText("Run the node that feeds this input to see its columns.")).toBeTruthy();
    expect(onLoadColumns).not.toHaveBeenCalledWith(2);
  });

  test("every column is listed, with no filter box, however many an input or its layers hold", () => {
    const columns = Array.from({ length: 20 }, (_, i) => `col_${i}`);
    const layered: InputScope = {
      slot: 1,
      label: "OSM",
      columns: [],
      layers: ["roads", "parks", "water"].map((name) => ({ name: `table_osm_${name}`, columns: columns.slice(0, 6) })),
    };
    const view = render(<ReferenceStrip widgets={[]} inputs={[{ slot: 0, columns }, layered]} onInsert={jest.fn()} />);
    openCategory(view.container, "inputs");
    fireEvent.click(screen.getByLabelText("Show the columns of input_0"));
    fireEvent.click(screen.getByLabelText("Show the columns of input_1"));
    expect(screen.queryAllByLabelText(/^Filter the columns of/)).toHaveLength(0);
    expect(screen.queryAllByPlaceholderText("Filter columns")).toHaveLength(0);
    // No field of any kind anywhere in the header.
    expect(view.container.querySelectorAll("[data-widget-strip] input, [data-widget-strip] textarea")).toHaveLength(0);
    const shown = Array.from(view.container.querySelectorAll('[data-input-columns="0"] [data-column-tag]')).map((c) => c.textContent);
    expect(shown).toEqual(columns);
    expect(view.container.querySelectorAll('[data-input-columns="1"] [data-column-tag]')).toHaveLength(18);
  });
});

describe("an input carrying several layers", () => {
  const layered: InputScope[] = [{
    slot: 0,
    label: "OSM",
    columns: [],
    layers: [
      { name: "table_osm_roads", columns: ["highway"], dtypes: { highway: "str" } },
      { name: "table_osm_buildings", columns: ["height"] },
    ],
  }];

  test("it opens to a tag per layer, each with its columns, in code as in a spec", () => {
    const onInsert = jest.fn();
    const view = render(<ReferenceStrip widgets={[]} inputs={layered} onInsert={onInsert} />);
    openCategory(view.container, "inputs");
    fireEvent.click(screen.getByLabelText("Show the columns of input_0"));
    const layers = view.container.querySelectorAll("[data-layer-tag]");
    expect(Array.from(layers).map((t) => t.textContent)).toEqual(["table_osm_roads", "table_osm_buildings"]);

    const drag = dragData();
    fireEvent.dragStart(layers[0], drag);
    expect(drag.store.get(INPUT_REF_MIME)).toBe("input_0:table_osm_roads");
    expect(drag.store.get("text/plain")).toBe("[!! input_0:table_osm_roads !!]");

    const column = view.container.querySelector('[data-column-layer="table_osm_buildings"][data-column-tag="height"]')!;
    fireEvent.click(column);
    expect(onInsert).toHaveBeenCalledWith("input_0:table_osm_buildings.height");
    expect(view.container.querySelector('[data-column-tag="highway"]')!.getAttribute("data-tooltip"))
      .toMatch(/^Column of layer table_osm_roads of input_0, str\. /);
  });

  test("a click on a layer tag inserts the layer chip; the input's tag stays the whole input", () => {
    const onInsert = jest.fn();
    const view = render(<ReferenceStrip widgets={[]} inputs={layered} onInsert={onInsert} />);
    openCategory(view.container, "inputs");
    fireEvent.click(screen.getByLabelText("Show the columns of input_0"));
    fireEvent.click(view.container.querySelector('[data-layer-tag="table_osm_buildings"]')!);
    expect(onInsert).toHaveBeenLastCalledWith("input_0:table_osm_buildings");
    fireEvent.click(view.container.querySelector('[data-input-tag="0"]')!);
    expect(onInsert).toHaveBeenLastCalledWith("input_0");
    expect(screen.queryByText(/This input carries the layers/)).toBeNull();
  });
});

describe("an input's index levels", () => {
  // trips.groupby(['borough', 'mode'])[['n']].sum(): the page shows borough
  // and mode as its first columns, but the next node holds them as its index,
  // so input_0['borough'] raises KeyError there.
  const trips = {
    slot: 0,
    label: "Trips",
    columns: ["borough", "mode", "n"],
    dtypes: { borough: "str", mode: "str", n: "int64" },
    indexColumns: ["borough", "mode"],
    // The next node's reset_index() makes columns borough and mode.
    resettableIndexColumns: ["borough", "mode"],
  };
  const grouped: InputScope[] = [trips];
  const HOW = "Drag into the code, or click to insert it at the cursor";

  function openColumns(inputs: InputScope[], onInsert = jest.fn()) {
    const view = render(<ReferenceStrip widgets={[]} inputs={inputs} onInsert={onInsert} />);
    openCategory(view.container, "inputs");
    fireEvent.click(screen.getByLabelText("Show the columns of input_0"));
    return (column: string) => view.container.querySelector(`[data-input-columns="0"] [data-column-tag="${column}"]`)!;
  }

  test("an index level's tag carries a key mark, names it an index level and says how to read it as a column", () => {
    const onInsert = jest.fn();
    const tag = openColumns(grouped, onInsert);

    // The columns keep their order and their names.
    expect(["borough", "mode", "n"].map((column) => tag(column).textContent)).toEqual(["borough", "mode", "n"]);
    const borough = tag("borough");
    const mark = borough.querySelector("svg");
    expect(mark).not.toBeNull();
    expect(mark!.getAttribute("aria-hidden")).toBe("true");
    expect(mark!.getAttribute("stroke")).toBe("currentColor");
    expect(borough.firstElementChild).toBe(mark);
    expect(borough.getAttribute("aria-label")).toBe("borough, index level of input_0");
    expect(borough.getAttribute("data-tooltip")).toBe(
      "Index level of input_0, str. The next node holds it as its index, not as a column: " +
        `input_0.reset_index() makes it one. ${HOW}`,
    );
    expect(tag("mode").querySelector("svg")).not.toBeNull();
    // It writes the column's chip, as any column's tag does.
    fireEvent.click(borough);
    expect(onInsert).toHaveBeenCalledWith("input_0.borough");
  });

  test("a column's tag beside it carries no mark and keeps its tooltip", () => {
    const n = openColumns(grouped)("n");
    expect(n.querySelector("svg")).toBeNull();
    expect(n.getAttribute("aria-label")).toBeNull();
    expect(n.getAttribute("data-tooltip")).toBe(`Column of input_0, int64. ${HOW}`);
  });

  test("with no dtype, its tooltip names it an index level all the same", () => {
    const noDtypes = { slot: 0, columns: ["borough", "n"], indexColumns: ["borough"], resettableIndexColumns: ["borough"] };
    const borough = openColumns([noDtypes])("borough");
    expect(borough.querySelector("svg")).not.toBeNull();
    expect(borough.getAttribute("data-tooltip")).toBe(
      "Index level of input_0. The next node holds it as its index, not as a column: " +
        `input_0.reset_index() makes it one. ${HOW}`,
    );
  });

  test("the mark sits before the name, 4px apart, the tag 6px from its left edge", () => {
    const css = fs.readFileSync(path.resolve(__dirname, "../../components/editing/widgets/WidgetTags.module.css"), "utf8");
    expect(declaredValue(css, ".indexTag", "display")).toBe("inline-flex");
    expect(declaredValue(css, ".indexTag", "align-items")).toBe("center");
    expect(declaredValue(css, ".indexTag", "gap")).toBe("4px");
    expect(declaredValue(css, ".indexTag", "padding-left")).toBe("6px");
  });

  test("a layer's columns carry no mark", () => {
    const osm = {
      slot: 0,
      label: "OSM",
      columns: [] as string[],
      indexColumns: ["highway"],
      layers: [{ name: "table_osm_roads", columns: ["highway"], dtypes: { highway: "str" } }],
    };
    const highway = openColumns([osm])("highway");
    expect(highway.querySelector("svg")).toBeNull();
    expect(highway.getAttribute("data-tooltip")).toMatch(/^Column of layer table_osm_roads of input_0, str\. /);
  });

  test("a level reset_index makes no column of says how code reads it in place, by its place in the index", () => {
    // trips.set_index([' m', 'borough']) beside a column borough: the second
    // level shows as level_1, and reset_index() raises (borough exists). The
    // first level's name cannot ride a chip, so it has no tag, but it holds
    // the index's first place.
    const clash = {
      slot: 0,
      label: "Trips",
      columns: ["level_1", "borough", "n"],
      dtypes: { level_1: "str", borough: "str", n: "int64" },
      indexColumns: [" m", "level_1"],
      resettableIndexColumns: [],
    };
    const level = openColumns([clash])("level_1");
    expect(level.querySelector("svg")).not.toBeNull();
    expect(level.getAttribute("aria-label")).toBe("level_1, index level of input_0");
    expect(level.getAttribute("data-tooltip")).toBe(
      "Index level of input_0, str. The next node holds it as its index, not as a column: " +
        `input_0.index.get_level_values(1) reads it. ${HOW}`,
    );
  });

  test("with no dtype, those words drop the type all the same", () => {
    // A level named __index_level_0__ shows as index; reset_index() makes a
    // column __index_level_0__.
    const renamed = { slot: 0, columns: ["index", "n"], indexColumns: ["index"], resettableIndexColumns: [] };
    const level = openColumns([renamed])("index");
    expect(level.getAttribute("data-tooltip")).toBe(
      "Index level of input_0. The next node holds it as its index, not as a column: " +
        `input_0.index.get_level_values(0) reads it. ${HOW}`,
    );
  });

  test("a layer's index levels carry the mark, and their words read the layer", () => {
    // A Python node's dict of two tables, its trips a groupby.
    const tables: InputScope = {
      slot: 0,
      label: "Tables",
      columns: [],
      layers: [
        {
          name: "trips",
          columns: ["borough", "mode", "n"],
          dtypes: { borough: "str", mode: "str", n: "int64" },
          indexColumns: ["borough", "mode"],
          resettableIndexColumns: ["borough"],
        },
        { name: "stops", columns: ["stop"], dtypes: { stop: "str" } },
      ],
    };
    const tag = openColumns([tables]);
    const borough = tag("borough");
    expect(borough.querySelector("svg")).not.toBeNull();
    expect(borough.getAttribute("aria-label")).toBe("borough, index level of layer trips of input_0");
    expect(borough.getAttribute("data-tooltip")).toBe(
      "Index level of layer trips of input_0, str. The next node holds it as its index, not as a column: " +
        `curio_layer(input_0, "trips", 0).reset_index() makes it one. ${HOW}`,
    );
    expect(tag("mode").getAttribute("data-tooltip")).toBe(
      "Index level of layer trips of input_0, str. The next node holds it as its index, not as a column: " +
        `curio_layer(input_0, "trips", 0).index.get_level_values(1) reads it. ${HOW}`,
    );
    expect(tag("n").querySelector("svg")).toBeNull();
    expect(tag("n").getAttribute("data-tooltip")).toBe(`Column of layer trips of input_0, int64. ${HOW}`);
    expect(tag("stop").querySelector("svg")).toBeNull();
  });

  test("a column of another input named like an index level carries no mark", () => {
    const stops = { slot: 1, label: "Stops", columns: ["borough", "stop"], dtypes: { borough: "str", stop: "str" } };
    const view = render(<ReferenceStrip widgets={[]} inputs={[trips, stops]} onInsert={jest.fn()} />);
    openCategory(view.container, "inputs");
    fireEvent.click(screen.getByLabelText("Show the columns of input_0"));
    fireEvent.click(screen.getByLabelText("Show the columns of input_1"));
    const tag = (slot: number, column: string) =>
      view.container.querySelector(`[data-input-columns="${slot}"] [data-column-tag="${column}"]`)!;

    expect(tag(0, "borough").querySelector("svg")).not.toBeNull();
    expect(tag(1, "borough").querySelector("svg")).toBeNull();
    expect(tag(1, "borough").getAttribute("data-tooltip")).toBe(`Column of input_1, str. ${HOW}`);
  });

  test.each(["javascript", "json"] as const)(
    "in a %s editor an index level's tag is a column's: only a Python node holds it as its index",
    (language) => {
      const { inputs: shown } = editorInputs(language, grouped, {});
      const view = render(<ReferenceStrip widgets={[]} inputs={shown} language={language} onInsert={jest.fn()} />);
      openCategory(view.container, "inputs");
      fireEvent.click(screen.getByLabelText("Show the columns of input_0"));
      const borough = view.container.querySelector('[data-input-columns="0"] [data-column-tag="borough"]')!;

      expect(borough.querySelector("svg")).toBeNull();
      expect(borough.getAttribute("data-index-level")).toBeNull();
      expect(borough.getAttribute("aria-label")).toBeNull();
      expect(borough.getAttribute("data-tooltip")).toBe(`Column of input_0, str. ${HOW}`);
    },
  );
});

describe("widget tags beside the inputs", () => {
  test("widget tags keep their strip and attributes", () => {
    const view = render(
      <ReferenceStrip
        widgets={[{ name: "factor", type: "number", default: 1 }]}
        inputs={inputs}
        onInsert={jest.fn()}
      />,
    );
    openCategory(view.container, "widgets");
    const tag = view.container.querySelector('[data-widget-strip] [data-widget-tag="factor"]')!;
    const drag = dragData();
    fireEvent.dragStart(tag, drag);
    expect(drag.store.get(WIDGET_REF_MIME)).toBe("factor");
  });

  test("nothing at all without inputs or widgets", () => {
    const view = render(<ReferenceStrip widgets={[]} inputs={[]} onInsert={jest.fn()} />);
    expect(view.container.innerHTML).toBe("");
  });
});
