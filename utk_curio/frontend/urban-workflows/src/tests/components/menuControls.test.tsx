/**
 * A menu in the Widgets tab (`options.choicesFrom`): a Choice whose control
 * lists the texts another node hands on. What it shows once that node ran,
 * before it did, after its list changed and once it is out of date; what a pick
 * saves; and the form that names the list. What a run does with the pick is in
 * the shared cases (`codeReferences.cases.json`).
 */
import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";

import WidgetsEditor from "../../components/editing/WidgetsEditor";
import type { InputScope } from "../../utils/references/codeReferences";
import type { WidgetDef, WidgetOptions } from "../../utils/widgets/widgetModel";

const SCHEMES = ["the first scheme", "WSM6", "Kessler"];
const NOT_RUN: InputScope = { slot: 0, label: "Schemes" };
const listed = (more: Partial<InputScope> = {}): InputScope => ({ ...NOT_RUN, dataType: "list", value: SCHEMES, ...more });

const menu = (value: string, options: WidgetOptions = {}): WidgetDef => ({
  name: "scheme", type: "choice", label: "Scheme", default: "", value, options: { choicesFrom: "input_0", ...options },
});

function renderEditor(overrides: Partial<React.ComponentProps<typeof WidgetsEditor>>) {
  const props: React.ComponentProps<typeof WidgetsEditor> = {
    userCode: "",
    sendReplacedCode: jest.fn(),
    nodeId: "n1",
    markersDirty: 0,
    widgets: [],
    onWidgetsChange: jest.fn(),
    language: "python",
    onResolveError: jest.fn(),
    ...overrides,
  };
  render(<WidgetsEditor {...props} />);
  return props;
}

const control = () => screen.getByLabelText("Scheme") as HTMLSelectElement;
const rowsOf = (select: HTMLSelectElement) => Array.from(select.options).map((option) => option.textContent);
const NOTES = /^Run Schemes|^From the last run/;

describe("the control", () => {
  test.each<[string, string, InputScope, string[], string | null]>([
    ["with a pick of the list", "WSM6", listed(), SCHEMES, null],
    ["with nothing picked", "", listed(), ["Nothing picked yet", ...SCHEMES], null],
    ["with a pick the list lacks", "BMJ", listed(), [...SCHEMES, "BMJ (not in the list now)"], null],
    ["before the node above ran", "WSM6", NOT_RUN, ["WSM6"], "Run Schemes to see the choices."],
    ["before that, with nothing picked", "", NOT_RUN, ["Nothing picked yet"], "Run Schemes, then pick one."],
    ["while the list is on its way", "WSM6", { ...NOT_RUN, dataType: "list", reading: true }, ["WSM6"], null],
    ["after a change above", "WSM6", listed({ outOfDate: true }), SCHEMES, "From the last run of Schemes, which has changed since"],
    ["of a table", "WSM6", { ...NOT_RUN, dataType: "dataframe" }, ["WSM6"], null],
    ["of a Data Pool of several inputs", "WSM6", listed({ several: true }), ["WSM6"], null],
  ])("%s", (_when, pick, input, rows, note) => {
    renderEditor({ widgets: [menu(pick)], inputs: [input] });

    expect(rowsOf(control())).toEqual(rows);
    expect(control().value).toBe(pick);
    // It takes a pick once its list is known.
    expect(control().disabled).toBe(rows.length === 1);
    expect(control().getAttribute("aria-invalid")).toBe(pick === "BMJ" ? "true" : null);
    expect(screen.queryByText(NOTES)?.textContent ?? null).toBe(note);
  });

  test("a pick the list lacks is said once, in the tab's list of problems", () => {
    renderEditor({ widgets: [menu("BMJ")], inputs: [listed()], userCode: "return [!! scheme !!]" });
    const said = screen.getAllByText('Scheme: "BMJ" is not in the list of Schemes now. Pick another.');
    expect(said.map((at) => at.closest("ul")?.getAttribute("aria-label"))).toEqual(["References that do not resolve"]);
  });

  test("two choices that look alike are told apart by their quotes", () => {
    renderEditor({ widgets: [menu("A")], inputs: [listed({ value: ["A", "A ", "B"] })] });
    expect(rowsOf(control())).toEqual(['"A"', '"A "', "B"]);
  });

  test("a pick is the widget's value, and nothing of the list is saved with it", () => {
    const onValueChange = jest.fn();
    const props = renderEditor({ widgets: [menu("WSM6")], inputs: [listed()], onValueChange });
    fireEvent.change(control(), { target: { value: "Kessler" } });
    expect(props.onWidgetsChange).toHaveBeenCalledWith([menu("Kessler")]);
    expect(onValueChange).toHaveBeenCalledTimes(1);
  });

  test("radio buttons show the same, and record the one clicked", () => {
    const props = renderEditor({ widgets: [menu("BMJ", { display: "radio" })], inputs: [listed()] });
    const group = within(screen.getByRole("radiogroup", { name: "Scheme" }));
    expect(group.getAllByRole("radio").map((radio) => (radio as HTMLInputElement).value)).toEqual([...SCHEMES, "BMJ"]);
    expect((group.getByLabelText("BMJ (not in the list now)") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(group.getByLabelText("Kessler"));
    expect(props.onWidgetsChange).toHaveBeenCalledWith([menu("Kessler", { display: "radio" })]);
  });
});

describe("the form", () => {
  const BLOCKS: InputScope = { slot: 1, label: "Blocks", dataType: "dict", value: { blocks: ["12", "174"], year: 2020 } };
  const LATER: InputScope = { slot: 2, label: "Later" };
  const LOTS: InputScope = { slot: 3, label: "Lots", dataType: "geodataframe" };
  const from = () => screen.getByLabelText("Choices come from") as HTMLSelectElement;
  const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
  const openForm = (name: string) => {
    click("Add widget");
    fireEvent.change(screen.getByLabelText("Widget name"), { target: { value: name } });
    fireEvent.change(screen.getByLabelText("Widget type"), { target: { value: "choice" } });
  };

  test("offers each list on an input, those under a key too, and a node that has not run", () => {
    renderEditor({ inputs: [listed(), BLOCKS, LATER, LOTS] });
    openForm("block");
    expect(rowsOf(from())).toEqual([
      "Typed here",
      "From input_0: 3 texts of Schemes",
      "From input_1.blocks: 2 texts of Blocks",
      "From input_2: Later, which has not run",
    ]);
  });

  test.each([["input_1.blocks", "12"], ["input_2", ""]])("adds a menu of %s, its default the first text there", (source, first) => {
    const props = renderEditor({ inputs: [listed(), BLOCKS, LATER] });
    openForm("block");
    fireEvent.change(from(), { target: { value: source } });
    expect(screen.queryByLabelText("Widget choices")).toBeNull();
    click("Add widget");
    expect(props.onWidgetsChange).toHaveBeenCalledWith([
      { name: "block", type: "choice", default: first, options: { choicesFrom: source } },
    ]);
  });

  test("says what is wrong with a list, which its node can still change, and adds the menu", () => {
    const props = renderEditor({ inputs: [{ slot: 0, label: "Years", dataType: "list", value: [2011, 2012] }] });
    openForm("year");
    fireEvent.change(from(), { target: { value: "input_0" } });
    expect(rowsOf(from())).toEqual(["Typed here", "From input_0: the list of Years"]);
    expect(screen.getByText("Years hands on numbers. A menu takes texts: hand on str(year) for each.")).toBeTruthy();
    click("Add widget");
    expect(props.onWidgetsChange).toHaveBeenCalledWith([
      { name: "year", type: "choice", default: "", options: { choicesFrom: "input_0" } },
    ]);
  });

  test("gives a menu whose input went another one, and keeps its pick", () => {
    const props = renderEditor({ widgets: [menu("Kessler", { choicesFrom: "input_?" })], inputs: [listed()] });
    click("Edit widget scheme");
    expect(from().value).toBe("input_?");
    expect(rowsOf(from())).toEqual(["Typed here", "From input_0: 3 texts of Schemes", "From input_?"]);
    expect((screen.getByRole("button", { name: "Save widget" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(from(), { target: { value: "input_0" } });
    click("Save widget");
    expect(props.onWidgetsChange).toHaveBeenCalledWith([{ ...menu("Kessler"), default: "the first scheme" }]);
  });

  test("offers no input to a node whose code is not Python", () => {
    renderEditor({ inputs: [listed()], language: "json" });
    openForm("block");
    expect(screen.queryByLabelText("Choices come from")).toBeNull();
    expect(screen.getByLabelText("Widget choices")).toBeTruthy();
  });

  test("has every input read while it is open, and only then", () => {
    const onReadInputs = jest.fn();
    renderEditor({ inputs: [NOT_RUN], onReadInputs });
    openForm("block");
    click("Cancel");
    expect(onReadInputs.mock.calls.map(([on]) => on)).toEqual([false, true, false]);
  });
});
