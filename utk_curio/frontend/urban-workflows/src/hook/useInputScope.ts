// A node's wired inputs, for its input chips and tags (#662): which circles
// have an edge, the node feeding each, what each holds, the columns read for
// it on request, and the scenario label its rows carry, which the scenario
// chips write (utils/scenarios/inputScenarios). And what a chip's hover shows
// of each input: the node feeding it and the state of its output, and its
// preview once read, from the same read as its columns. The value on a
// circle a dataset widget of the node is picked by (`options.pickedBy`), or a
// menu lists (`options.choicesFrom`), is read as it arrives, so the widget
// shows the dataset that value picks, or its choices.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFlowContext } from "../providers/FlowProvider";
import { executionInputRef, gathersInputs } from "../utils/flowOutputRef";
import { circleValue, emptyWiredSlots, holdsValuePerCircle, wiredInputSlots } from "../utils/inputSlots";
import type { InputScope } from "../utils/references/codeReferences";
import {
    changedSince,
    columnsOfPreview,
    hasNoColumns,
    inputScopeFor,
    inputSourcesFor,
    inputValueKey,
    readInputPreview,
    readInputValue,
    type InputColumns,
    type InputPreview,
    type InputPreviewState,
} from "../utils/references/inputScope";
import { resolveNodeDisplayLabel } from "../utils/palettePackageFactoryDraft";
import { inputScenarios } from "../utils/scenarios/inputScenarios";
import type { Scenario } from "../utils/scenarios/scenarioModel";
import { pickedSlotsOf } from "../utils/widgets/widgetModel";

function labelOf(data: any): string | null {
    try {
        return resolveNodeDisplayLabel(data) || null;
    } catch {
        return null;
    }
}

/** The kind of node, as its template names it, whatever its title. */
function kindOf(data: any): string | null {
    return labelOf({ ...data, title: undefined });
}

/** What the node of *data* reads on its inputs; *forMap* for an Autark node, which finds a table by the names a map does,
 *  and *whole* for one whose code gets the value on each circle, of a Data Pool the inputs it gathered. */
export function useInputScope(data: any, forMap = false, whole = false): {
    inputs: InputScope[];
    /** Wired circles that hold no value yet. */
    emptyInputs: number[];
    loadColumns: (slot: number) => void;
    /** Each wired input's preview, by circle: the node that feeds it and the
     * state of its output, and what the input holds once it is read. */
    previews: Record<number, InputPreviewState>;
    /** Read input *slot*, once per value: a chip's hover asks as it shows, as
     * the header asks for the columns, which this same read gives. */
    loadPreview: (slot: number) => void;
    /** Read the value on every circle too, while a form lists what a menu can
     * take its choices from. */
    readEvery: (on: boolean) => void;
} {
    const flow = useFlowContext() as {
        nodes?: any[];
        edges?: any[];
        scenarios?: Scenario[];
        nodeExecStatus?: Record<string, string>;
    };
    const nodes = flow?.nodes ?? [];
    const edges = flow?.edges ?? [];
    const scenarios = flow?.scenarios ?? [];
    const [readCount, setReadCount] = useState(0);
    const keyed = useRef(new Map<string, InputPreview>());
    const inline = useRef(new WeakMap<object, InputPreview>());
    const reading = useRef(new Set<unknown>());
    // An inline value has no key, so it is known by a number of its own.
    const inlineIds = useRef(new WeakMap<object, number>());
    const inlineCount = useRef(0);

    // What each circle holds, as the run reads it (utils/inputSlots): a
    // growing node holds a value per circle, a node with several ports a value
    // per port, port k on circle k; any other node holds one, on circle 0.
    const valueOf = useCallback(
        (slot: number): unknown => circleValue(data, slot),
        [data.inputSlots, data.portInputs, data.input],
    );
    // What the editor reads of it: with *whole*, the several inputs that a Data
    // Pool or a view gathered, as the list the code gets, one object for each
    // value. A picked dataset widget reads what the circle holds.
    const lists = useRef(new WeakMap<object, unknown>());
    const givenOf = (held: any): unknown => {
        if (!whole || !gathersInputs(held)) return held;
        if (!lists.current.has(held)) lists.current.set(held, executionInputRef(held));
        return lists.current.get(held);
    };
    const previewOf = (held: unknown): InputPreview | undefined => {
        const value = givenOf(held);
        const key = inputValueKey(value);
        if (key) return keyed.current.get(key);
        return value && typeof value === "object" ? inline.current.get(value as object) : undefined;
    };
    const columnsOf = (held: unknown): InputColumns | undefined => {
        // A value or a raster is no table: it has no columns, with nothing to read.
        if (hasNoColumns(givenOf(held))) return { columns: [], dtypes: {} };
        const preview = previewOf(held);
        return preview ? columnsOfPreview(preview) : undefined;
    };
    const identityOf = (held: unknown): string => {
        const value = givenOf(held);
        const key = inputValueKey(value);
        if (key || !value || typeof value !== "object") return key ?? String(value);
        let id = inlineIds.current.get(value as object);
        if (id === undefined) {
            inlineCount.current += 1;
            id = inlineCount.current;
            inlineIds.current.set(value as object, id);
        }
        return `inline ${id}`;
    };

    // The value on each circle a dataset widget is picked by or a menu lists,
    // read once per value it holds, by the value's key.
    const pickedValues = useRef(new Map<string, unknown>());
    const pickedReading = useRef(new Set<string>());
    // Those a read gave no value of, until the circle is read again.
    const pickedFailed = useRef(new Set<string>());
    const [every, readEvery] = useState(false);
    const pickedSlots = every ? wiredInputSlots(edges, data.nodeId) : pickedSlotsOf(data.widgets, true);
    const pickedKeys = pickedSlots.map((slot) => inputValueKey(valueOf(slot)));
    const pickedSignature = JSON.stringify([pickedSlots, pickedKeys]);
    useEffect(() => {
        pickedSlots.forEach((slot, index) => {
            const key = pickedKeys[index];
            if (!key || pickedValues.current.has(key) || pickedReading.current.has(key)) return;
            pickedReading.current.add(key);
            pickedFailed.current.delete(key);
            readInputValue(valueOf(slot))
                .catch((): unknown => undefined)
                .then((value) => {
                    pickedReading.current.delete(key);
                    if (value === undefined) pickedFailed.current.add(key);
                    else pickedValues.current.set(key, value);
                    setReadCount((n) => n + 1);
                });
        });
    }, [pickedSignature]);

    /** What a widget of the node knows of the value on circle *slot*: the value
     * once it is read, that it is on its way, or that it could not be read;
     * and whether what made it changed since. */
    const readOf = (slot: number): Pick<InputScope, "value" | "reading" | "unreadable" | "several" | "outOfDate"> => {
        const held = valueOf(slot);
        if (held == null || held === "") return {};
        const key = inputValueKey(held);
        const changed = changedSince(data.nodeId, slot, edges, nodes, flow?.nodeExecStatus ?? {});
        return {
            ...(key && pickedValues.current.has(key)
                ? { value: pickedValues.current.get(key) }
                : key && !pickedFailed.current.has(key) ? { reading: true } : { unreadable: true }),
            ...(gathersInputs(held) ? { several: true } : {}),
            ...(changed ? { outOfDate: true } : {}),
        };
    };
    const labels = new Map(inputScenarios(data.nodeId, nodes, edges, scenarios).map((input) => [input.slot, input.label]));
    const computed = inputScopeFor(data.nodeId, edges, nodes, valueOf, labelOf, columnsOf).map((input) => ({
        ...input,
        ...(labels.has(input.slot) ? { scenario: labels.get(input.slot) } : {}),
        ...(pickedSlots.includes(input.slot) ? readOf(input.slot) : {}),
    }));
    // The same list keeps its identity, so editors do not redraw their chips
    // whenever an unrelated node moves; a box renamed or recolored is a new
    // one. A value goes by its key: a menu's list can be long.
    const signature = JSON.stringify([computed, pickedKeys], (name, part) => (name === "value" ? undefined : part));
    const inputs = useMemo(() => computed, [signature, readCount]);

    const sources = inputSourcesFor(data.nodeId, edges, nodes, valueOf, kindOf, flow?.nodeExecStatus ?? {});
    const computedPreviews: Record<number, InputPreviewState> = {};
    for (const [slot, source] of Object.entries(sources)) {
        const preview = previewOf(valueOf(Number(slot)));
        computedPreviews[Number(slot)] = preview ? { source, preview } : { source };
    }
    // The same, while no source changes state and no input changes value.
    const previewsSignature = JSON.stringify(
        Object.entries(sources).map(([slot, source]) => [slot, source, identityOf(valueOf(Number(slot)))]),
    );
    const previews = useMemo(() => computedPreviews, [previewsSignature, readCount]);

    const loadPreview = useCallback(
        (slot: number) => {
            const value = givenOf(valueOf(slot));
            if (value == null || value === "" || previewOf(value) !== undefined) return;
            const marker = inputValueKey(value) ?? value;
            if (reading.current.has(marker)) return;
            reading.current.add(marker);
            readInputPreview(value, forMap, whole)
                .catch((): InputPreview => ({ kind: "unreadable" }))
                .then((preview) => {
                    const key = inputValueKey(value);
                    if (key) keyed.current.set(key, preview);
                    else if (typeof value === "object") inline.current.set(value as object, preview);
                    reading.current.delete(marker);
                    setReadCount((n) => n + 1);
                });
        },
        [valueOf, forMap, whole],
    );

    // The header reads an input for its columns, which a value or a raster has
    // none of: either is read only for its preview, as its tooltip shows.
    const loadColumns = useCallback(
        (slot: number) => {
            if (!hasNoColumns(givenOf(valueOf(slot)))) loadPreview(slot);
        },
        [valueOf, loadPreview],
    );

    // Only a node holding a value per circle, a growing node or one with
    // several ports, waits for all of them; a node with one input runs as it
    // always has.
    const wiredSlots = inputs.map((i) => i.slot);
    const perCircle = holdsValuePerCircle(data);
    const held: unknown[] = [];
    if (perCircle) {
        for (const slot of wiredSlots) held[slot] = valueOf(slot);
    }
    const emptyInputs = perCircle || inputs.length > 1 ? emptyWiredSlots(held, wiredSlots) : [];
    return { inputs, emptyInputs, loadColumns, previews, loadPreview, readEvery };
}
