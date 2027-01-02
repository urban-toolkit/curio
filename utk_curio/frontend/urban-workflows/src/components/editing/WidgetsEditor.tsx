import React, { useEffect, useMemo, useRef, useState } from "react";

import styles from "./widgets/WidgetTags.module.css";
import { WidgetTag } from "./widgets/WidgetTag";
import { WidgetControl } from "./widgets/WidgetControl";
import { WidgetForm } from "./widgets/WidgetForm";
import { SelectionSection } from "./widgets/SelectionTags";
import { checkWidgetValue, effectiveValue, type WidgetDef } from "../../utils/widgets/widgetModel";
import { changeableOnDashboard } from "../../utils/widgets/dashboardControls";
import { agentMarkClass, type WidgetMarks } from "./agentChangeMarks";
import type { SelectionTag } from "../../utils/references/selectionTags";
import type { SelectionView } from "../../hook/useSelectionViews";
import {
    describeEmptyInputs,
    describeReferenceProblems,
    runsAsPython,
    waitsForData,
    withMenu,
    type CodeLanguage,
    type InputScope,
} from "../../utils/references/codeReferences";
import { nodeCode } from "../../utils/references/documentCall";

const NO_INPUTS: InputScope[] = [];
const NO_SLOTS: number[] = [];
const NO_SELECTIONS: SelectionTag[] = [];
const NO_VIEWS: SelectionView[] = [];
const NO_NODE_IDS: ReadonlySet<string> = new Set();
const keepSelections = () => {};

type WidgetsEditorProps = {
    userCode: any; // grammar or python, references unresolved
    sendReplacedCode: (code: string) => void; // bubble up the code with the references resolved
    nodeId: string;
    markersDirty: number; // a change of this count resolves the references and sends the code on
    /** #662: the node's widgets, declared here and saved at metadata.widgets. */
    widgets: WidgetDef[];
    onWidgetsChange: (widgets: WidgetDef[]) => void;
    /** #845: a widget's value changed, not its declaration. */
    onValueChange?: () => void;
    /** The language the node's code is written in, which decides how a value is written into it. */
    language: CodeLanguage;
    /** The grammar of a JSON document: in a Vega-Lite spec (`VEGA_LITE`), a
     * column's name is written escaped where Vega-Lite reads a field. */
    grammar?: string;
    /** The function that takes the node's document as it runs (`DocumentRun`). */
    run?: string;
    /** A reference that cannot be resolved: the run ends with this message. */
    onResolveError: (message: string) => void;
    /** The node's wired inputs, which its input and column references name. */
    inputs?: InputScope[];
    /** Asks for the value of each of *inputs* while a widget's form is open,
     * which lists what a menu can take its choices from. */
    onReadInputs?: (on: boolean) => void;
    /** Wired circles that hold no value yet: a run waits for them. */
    emptyInputs?: number[];
    /** The circles of an Autark node that may stay empty (`ReferenceScope`). */
    mayStayEmpty?: readonly number[];
    /** The node's selection tags, `[!! selection name !!]`, saved at metadata.selections. */
    selections?: SelectionTag[];
    onSelectionsChange?: (selections: SelectionTag[]) => void;
    /** The views a selection tag can read: the dataflow's Vega-Lite and Autark nodes. */
    views?: SelectionView[];
    /** Every node of the dataflow, so a tag whose view was deleted says so. */
    nodeIds?: ReadonlySet<string>;
    customWidgetsCallback?: any;
    data?: any;
    disableWidgets?: boolean; // freeze the widget controls instead of hiding them
    /** On a dashboard's tile (#1117): a viewer changes the values, except a
     * read-only kind's, and nothing else (no tags to drag, no edits). */
    valuesOnly?: boolean;
    /** The widgets an agent's change just set, marked for a moment. */
    marks?: WidgetMarks | null;
};

type Editing = { mode: "add" } | { mode: "edit"; name: string } | null;

/**
 * A node's Widgets tab (#662). Widgets are declared here, not typed into the
 * code: each one shows as a tag, which is dragged into the code (or clicked in
 * the strip above it) as a `[!! name !!]` reference. On a run, every reference
 * is replaced by its widget's value before the code goes to the sandbox.
 */
function WidgetsEditor({
    userCode,
    sendReplacedCode,
    nodeId,
    markersDirty,
    widgets,
    onWidgetsChange,
    onValueChange,
    language,
    grammar,
    run,
    onResolveError,
    inputs = NO_INPUTS,
    onReadInputs,
    emptyInputs = NO_SLOTS,
    mayStayEmpty = NO_SLOTS,
    selections = NO_SELECTIONS,
    onSelectionsChange = keepSelections,
    views = NO_VIEWS,
    nodeIds = NO_NODE_IDS,
    customWidgetsCallback,
    disableWidgets,
    valuesOnly = false,
    marks = null,
}: WidgetsEditorProps) {
    // Tags, edits and selections are the dataflow's author's, never a viewer's.
    const frozen = disableWidgets || valuesOnly;
    const markersDirtyBypass = useRef(false);
    const [editing, setEditing] = useState<Editing>(null);
    const scope = useMemo(
        () => ({ widgets, inputs, selections, mayStayEmpty }),
        [widgets, inputs, selections, mayStayEmpty],
    );
    const shown = useMemo(() => widgets.map((widget) => withMenu(widget, inputs)), [widgets, inputs]);
    // Only what runs as Python reads a menu.
    const sources = runsAsPython(language) ? inputs : NO_INPUTS;
    useEffect(() => onReadInputs?.(editing !== null && runsAsPython(language)), [editing, language]);

    useEffect(() => {
        if (markersDirtyBypass.current) {
            const { code, problems } = nodeCode(String(userCode ?? ""), scope, language, { grammar, run });
            if (emptyInputs.length > 0) onResolveError(describeEmptyInputs(emptyInputs, inputs));
            else if (problems.length > 0) onResolveError(describeReferenceProblems(problems));
            else sendReplacedCode(code);
        }
        markersDirtyBypass.current = true;
    }, [markersDirty]);

    useEffect(() => {
        if (customWidgetsCallback != undefined) {
            customWidgetsCallback(document.getElementById("widgetsEditor" + nodeId));
        }
    }, []);

    // An empty Data waits for its data, which its own control says
    // (waitsForData); a run still refuses it. Where a document is no JSON is
    // for its editor and its run to say: it is no reference.
    const problems = useMemo(
        () => nodeCode(String(userCode ?? ""), scope, language, { grammar, run }).problems
            .filter((problem) => problem.reference !== "" && !waitsForData(problem, scope)),
        [userCode, scope, language, grammar, run],
    );

    const setValue = (name: string, value: any) => {
        onWidgetsChange(widgets.map((w) => (w.name === name ? { ...w, value } : w)));
        onValueChange?.();
    };

    const saveEdited = (previous: WidgetDef, next: WidgetDef) => {
        // The set value survives an edit that keeps it valid.
        const keep =
            previous.value !== undefined &&
            previous.type === next.type &&
            checkWidgetValue(next, previous.value) === null;
        const edited: WidgetDef = keep ? { ...next, value: previous.value } : next;
        onWidgetsChange(widgets.map((w) => (w.name === previous.name ? edited : w)));
        setEditing(null);
    };

    return (
        <div
            id={"widgetsEditor" + nodeId}
            className={`nowheel nodrag ${styles.panel}`}
            data-widgets-panel="true"
        >
            {widgets.length === 0 && editing === null ? (
                <p className={styles.empty}>
                    No widgets yet. Add one, then drag its tag into the code.
                </p>
            ) : null}
            {widgets.map((widget, at) =>
                editing?.mode === "edit" && editing.name === widget.name ? (
                    <WidgetForm
                        key={widget.name}
                        initial={widget}
                        others={widgets.filter((w) => w.name !== widget.name)}
                        inputs={sources}
                        onSave={(next) => saveEdited(widget, next)}
                        onCancel={() => setEditing(null)}
                    />
                ) : (
                    <div
                        key={widget.name}
                        className={marks?.names.has(widget.name) ? `${styles.row} ${agentMarkClass(marks.tint)}` : styles.row}
                        data-widget-row={widget.name}
                        data-agent-change={marks?.names.has(widget.name) ? "true" : undefined}
                    >
                        <span className={styles.rowLabel}>{widget.label || widget.name}</span>
                        <WidgetTag name={widget.name} disabled={frozen} />
                        <span className={styles.rowControl}>
                            <WidgetControl
                                widget={shown[at]}
                                value={effectiveValue(widget)}
                                disabled={disableWidgets || (valuesOnly && !changeableOnDashboard(widget))}
                                onChange={(value) => setValue(widget.name, value)}
                            />
                        </span>
                        {!valuesOnly ? (
                            <span className={styles.rowActions}>
                                <button
                                    type="button"
                                    className={styles.button}
                                    aria-label={`Edit widget ${widget.name}`}
                                    disabled={disableWidgets || editing !== null}
                                    onClick={() => setEditing({ mode: "edit", name: widget.name })}
                                >
                                    Edit
                                </button>
                                <button
                                    type="button"
                                    className={styles.danger}
                                    aria-label={`Delete widget ${widget.name}`}
                                    disabled={disableWidgets || editing !== null}
                                    onClick={() => onWidgetsChange(widgets.filter((w) => w.name !== widget.name))}
                                >
                                    Delete
                                </button>
                            </span>
                        ) : null}
                    </div>
                ),
            )}
            {valuesOnly ? null : editing?.mode === "add" ? (
                <WidgetForm
                    others={widgets}
                    inputs={sources}
                    onSave={(def) => {
                        onWidgetsChange([...widgets, def]);
                        setEditing(null);
                    }}
                    onCancel={() => setEditing(null)}
                />
            ) : (
                <button
                    type="button"
                    className={`${styles.primary} ${styles.add}`}
                    disabled={disableWidgets || editing !== null}
                    onClick={() => setEditing({ mode: "add" })}
                >
                    Add widget
                </button>
            )}
            <SelectionSection
                selections={selections}
                onSelectionsChange={onSelectionsChange}
                views={views}
                allNodeIds={nodeIds}
                disabled={frozen}
                locked={editing !== null}
            />
            {problems.length > 0 ? (
                <ul className={styles.problems} aria-label="References that do not resolve">
                    {problems.map((p, index) => (
                        <li key={`${index}:${p.reference}`}>{p.message}</li>
                    ))}
                </ul>
            ) : null}
        </div>
    );
}

export default WidgetsEditor;
