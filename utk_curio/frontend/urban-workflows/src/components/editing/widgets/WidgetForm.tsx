import React, { useState } from "react";
import styles from "./WidgetTags.module.css";
import { WidgetControl } from "./WidgetControl";
import { DatasetWidgetContext, type DatasetWidgetNode } from "./datasetWidgetContext";
import {
  CHOICE_KINDS,
  NUMERIC_KINDS,
  WIDGET_KINDS,
  WIDGET_KIND_LABELS,
  checkWidgetDef,
  dateTimeValue,
  defaultValueFor,
  isPicked,
  listedChoices,
  pickedChoices,
  type WidgetDef,
  type WidgetKind,
  type WidgetOptions,
  type WidgetValue,
} from "../../../utils/widgets/widgetModel";
import { inputName, menuChoices, withMenu, type InputScope } from "../../../utils/references/codeReferences";

/** What a dataset widget's default control knows of a node: nothing, so it
 * offers no Choose file. */
const FORM_DATASET_NODE: DatasetWidgetNode = { describe: () => undefined, dropping: false };

const parseChoices = (text: string): string[] =>
  text
    .split(",")
    .map((c) => c.trim())
    .filter((c) => c.length > 0);

/** A typed bound or step: a number, or nothing when the field is empty. */
const parseNumber = (text: string): number | undefined => (text.trim() === "" ? undefined : Number(text));

const numberText = (n: number | undefined) => (n === undefined ? "" : String(n));

/** One list a menu can take its choices from. */
interface MenuSource {
  /** The `choicesFrom` that names it. */
  from: string;
  text: string;
  choices: string[];
  problem: string | null;
}

/** What the menu *name* can take its choices from: each list on an input, or
 * under a key of the dict on one, an input that holds nothing yet, and *held*,
 * what the menu has now. */
function menuSources(name: string, inputs: readonly InputScope[], held: string): MenuSource[] {
  const found = inputs.flatMap((input): MenuSource[] => {
    const at = inputName(input.slot);
    const source = input.label ?? at;
    if (!("value" in input)) {
      return input.dataType ? [] : [{ from: at, text: `From ${at}: ${source}, which has not run`, choices: [], problem: null }];
    }
    const lists = Array.isArray(input.value)
      ? [at]
      : Object.entries(input.value ?? {}).filter(([, one]) => Array.isArray(one)).map(([key]) => `${at}.${key}`);
    return lists.map((from) => {
      const { choices, problem } = menuChoices({ name, type: "choice", default: "", options: { choicesFrom: from } }, input);
      const what = choices ? `${choices.length.toLocaleString("en-US")} ${choices.length === 1 ? "text" : "texts"}` : "the list";
      return { from, text: `From ${from}: ${what} of ${source}`, choices: choices ?? [], problem };
    });
  });
  return held === "" || found.some(({ from }) => from === held)
    ? found
    : [...found, { from: held, text: `From ${held}`, choices: [], problem: null }];
}

/**
 * Adding a widget, or editing one (#662). An existing widget keeps its name:
 * the code's references name it, so a new name is a new widget. A choice's
 * choices are typed, or come from a list on one of *inputs*.
 */
export function WidgetForm({
  initial,
  others,
  inputs = [],
  onSave,
  onCancel,
}: {
  initial?: WidgetDef;
  others: WidgetDef[];
  inputs?: readonly InputScope[];
  onSave: (def: WidgetDef) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [type, setType] = useState<WidgetKind>(initial?.type ?? "number");
  const [label, setLabel] = useState(initial?.label ?? "");
  const [choicesText, setChoicesText] = useState(listedChoices(initial?.options).join(", "));
  const [display, setDisplay] = useState<"dropdown" | "radio">(initial?.options?.display ?? "dropdown");
  const [minText, setMinText] = useState(numberText(initial?.options?.min));
  const [maxText, setMaxText] = useState(numberText(initial?.options?.max));
  const [stepText, setStepText] = useState(numberText(initial?.options?.step));
  const [units, setUnits] = useState(initial?.options?.units ?? "");
  const [def, setDef] = useState<WidgetValue>(initial ? initial.default : defaultValueFor("number"));

  const choices = parseChoices(choicesText);
  // The input a choice's choices come from, "" for typed ones.
  const [from, setFrom] = useState(initial?.options?.choicesFrom ?? "");
  const sources = type === "choice" ? menuSources(name.trim(), inputs, from) : [];
  const listed = type === "choice" && from !== "";
  const pickFrom = (next: string) => {
    setFrom(next);
    const offered = next === "" ? choices : sources.find((source) => source.from === next)?.choices ?? [];
    if (typeof def !== "string" || !offered.includes(def)) setDef(offered[0] ?? "");
  };
  const bounds = { min: parseNumber(minText), max: parseNumber(maxText), step: parseNumber(stepText) };

  const optionsFor = (kind: WidgetKind): WidgetOptions | undefined => {
    if (CHOICE_KINDS.includes(kind)) {
      return {
        ...(kind === "choice" && from !== "" ? { choicesFrom: from } : { choices }),
        ...(kind === "choice" && display === "radio" ? { display } : {}),
      };
    }
    if (NUMERIC_KINDS.includes(kind)) {
      const out: WidgetOptions = {};
      if (bounds.min !== undefined) out.min = bounds.min;
      if (bounds.max !== undefined) out.max = bounds.max;
      if (bounds.step !== undefined) out.step = bounds.step;
      if (units.trim()) out.units = units.trim();
      return Object.keys(out).length > 0 ? out : undefined;
    }
    // A dataset widget an input picks keeps how it is picked: the form has
    // no field for it.
    if (kind === "dataset" && initial && isPicked(initial)) {
      return { pickedBy: initial.options?.pickedBy, choices: pickedChoices(initial) };
    }
    return undefined;
  };

  const options = optionsFor(type);
  const candidate: WidgetDef = {
    name: name.trim(),
    type,
    default: def,
    ...(label.trim() ? { label: label.trim() } : {}),
    ...(options ? { options } : {}),
  };
  const problem = checkWidgetDef(candidate, others);
  // A list a menu takes nothing of is said and kept: its node can hand on another.
  const said = problem ?? sources.find((source) => source.from === from)?.problem;

  // A slider's default follows its bounds, so a new bound does not leave it outside.
  const setBound = (which: "min" | "max", text: string) => {
    (which === "min" ? setMinText : setMaxText)(text);
    const bound = parseNumber(text);
    if (type !== "slider" || typeof def !== "number" || bound === undefined || !Number.isFinite(bound)) return;
    if ((which === "min" && def < bound) || (which === "max" && def > bound)) setDef(bound);
  };

  return (
    <div className={styles.form} data-widget-form="true">
      <label>
        Name
        <input
          type="text"
          aria-label="Widget name"
          value={name}
          disabled={initial !== undefined}
          placeholder="season"
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label>
        Type
        <select
          aria-label="Widget type"
          value={type}
          onChange={(e) => {
            const next = e.target.value as WidgetKind;
            setType(next);
            if (next === "slider" && minText === "" && maxText === "") {
              // A slider needs bounds; start it at 0 to 100.
              setMinText("0");
              setMaxText("100");
              setDef(0);
            } else if (next === "datetime") {
              setDef(dateTimeValue(new Date()));
            } else if (next === "date") {
              setDef(dateTimeValue(new Date()).slice(0, 10));
            } else {
              setDef(defaultValueFor(next, optionsFor(next)));
            }
          }}
        >
          {WIDGET_KINDS.map((kind) => (
            <option key={kind} value={kind}>
              {WIDGET_KIND_LABELS[kind]}
            </option>
          ))}
        </select>
      </label>
      <label>
        Label
        <input
          type="text"
          aria-label="Widget label"
          value={label}
          placeholder="Shown beside the control"
          onChange={(e) => setLabel(e.target.value)}
        />
      </label>
      {sources.length > 0 ? (
        <label>
          Choices
          <select aria-label="Widget choices from" value={from} onChange={(e) => pickFrom(e.target.value)}>
            <option value="">Typed here</option>
            {sources.map((source) => (
              <option key={source.from} value={source.from}>
                {source.text}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      {CHOICE_KINDS.includes(type) && !listed ? (
        <label>
          Choices, separated by commas
          <input
            type="text"
            aria-label="Widget choices"
            value={choicesText}
            placeholder="summer, winter"
            onChange={(e) => {
              setChoicesText(e.target.value);
              const next = parseChoices(e.target.value);
              if (type === "choice") {
                if (typeof def !== "string" || !next.includes(def)) setDef(next[0] ?? "");
              } else {
                setDef(next.filter((c) => Array.isArray(def) && (def as unknown[]).includes(c)));
              }
            }}
          />
        </label>
      ) : null}
      {type === "choice" ? (
        <label>
          Show as
          <select
            aria-label="Widget display"
            value={display}
            onChange={(e) => setDisplay(e.target.value as "dropdown" | "radio")}
          >
            <option value="dropdown">A dropdown</option>
            <option value="radio">Radio buttons</option>
          </select>
        </label>
      ) : null}
      {NUMERIC_KINDS.includes(type) ? (
        <span className={styles.bounds}>
          <label>
            Minimum
            <input
              type="number"
              step="any"
              aria-label="Widget minimum"
              value={minText}
              placeholder={type === "slider" ? "" : "none"}
              onChange={(e) => setBound("min", e.target.value)}
            />
          </label>
          <label>
            Maximum
            <input
              type="number"
              step="any"
              aria-label="Widget maximum"
              value={maxText}
              placeholder={type === "slider" ? "" : "none"}
              onChange={(e) => setBound("max", e.target.value)}
            />
          </label>
          <label>
            Step
            <input
              type="number"
              step="any"
              aria-label="Widget step"
              value={stepText}
              placeholder="any"
              onChange={(e) => setStepText(e.target.value)}
            />
          </label>
          <label>
            Units
            <input
              type="text"
              aria-label="Widget units"
              value={units}
              placeholder="m, %"
              onChange={(e) => setUnits(e.target.value)}
            />
          </label>
        </span>
      ) : null}
      <div className={styles.field}>
        Default
        {/* A dataset widget is set by a drop on its node, not here: its
            default control takes no file of its own. */}
        <DatasetWidgetContext.Provider value={FORM_DATASET_NODE}>
          <WidgetControl widget={withMenu(candidate, inputs)} value={def} onChange={setDef} ariaLabel="Widget default" />
        </DatasetWidgetContext.Provider>
      </div>
      {said ? <p className={styles.problem}>{said}</p> : null}
      <span className={styles.formActions}>
        <button type="button" className={styles.button} onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className={styles.primary} disabled={problem !== null} onClick={() => onSave(candidate)}>
          {initial ? "Save widget" : "Add widget"}
        </button>
      </span>
    </div>
  );
}

export default WidgetForm;
