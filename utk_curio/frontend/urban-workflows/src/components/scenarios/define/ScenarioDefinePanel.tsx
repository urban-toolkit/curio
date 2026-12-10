import React, { useEffect, useMemo, useState } from "react";
import { useStore, type ReactFlowState } from "reactflow";
import { v4 as uuid } from "uuid";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faXmark } from "@fortawesome/free-solid-svg-icons";

import { useFlowContext } from "../../../providers/FlowProvider";
import { useToastContext } from "../../../providers/ToastProvider";
import type { Scenario } from "../../../utils/scenarios/scenarioModel";
import {
  nextScenarioColor,
  nextScenarioName,
  scenarioNameProblem,
  setNameProblem,
  uniqueSetName,
} from "../../../utils/scenarios/scenarioEdits";
import { inferContextOutcomes, keptContextOutcomes, newSetId } from "../../../utils/scenarios/scenarioSets";
import { HeaderDrawer } from "../../layout/HeaderDrawer";
import modal from "../../modal-content.module.css";
import { nodeLabel } from "../scenarioLabels";
import { useScenarioUi, type ScenarioDefine } from "../scenarioUi";
import styles from "./ScenarioDefinePanel.module.css";

const STEPS = ["Scenario-specific nodes", "Shared context & outcomes", "Name & set"];

type SetChoice = { kind: "new"; name: string } | { kind: "existing"; setId: string };
type Shared = "context" | "outcomes";
/** A list the panel edits: the scenario's own nodes, or a shared one. */
type Part = "nodes" | Shared;

/** The ids of the nodes selected on the canvas, as React Flow holds them. */
const selectedOf = (s: ReactFlowState) =>
  Array.from(s.nodeInternals.values())
    .filter((n) => n.selected && !n.hidden)
    .map((n) => n.id)
    .join("\n");

export interface ScenarioDefinePanelProps {
  define: ScenarioDefine;
  /** At rest beside the canvas; false while it slides in or out. */
  presented: boolean;
  /** Its exit slide ended. */
  onExitComplete: () => void;
}

/**
 * Define scenario, a drawer beside the canvas so the canvas stays usable
 * (`HeaderDrawer`'s `beside`): a drawer opened while it is open slides in over
 * it, and closing that drawer comes back to it as it was.
 *
 * 1. Scenario-specific nodes: the person selects on the canvas the nodes unique to the
 *    scenario and adds them (the canvas selection when the panel opened is
 *    there already), or removes one with ×, as in step 2.
 * 2. Shared context & outcomes: Curio infers the shared context (every node upstream
 *    of them) and the outcomes (every node downstream), which the canvas
 *    marks; the person confirms them, removes some, or adds selected nodes,
 *    the outcomes only a node the scenario feeds.
 * 3. Name & set: the scenario is named, given a color, and put in one of this dataflow's
 *    scenario sets, or in a new one, named there. Save scenario writes it;
 *    nothing is written before. A set is renamed with its pencil in the
 *    Scenario Catalog drawer's In project tab.
 *
 * Opened on a saved scenario (Edit scenario, "edit"), it is the same three
 * steps, starting from what the scenario keeps: its nodes, its context and
 * outcomes, its name, color and set. Its Save changes the scenario in place,
 * from step 2 on.
 */
export function ScenarioDefinePanel({ define, presented, onExitComplete }: ScenarioDefinePanelProps) {
  const { scenarios, scenarioSets, nodes, edges, setScenarios, workflowNameRef } = useFlowContext();
  const { setDefine, setPreview } = useScenarioUi();
  const { showToast } = useToastContext();

  const editing = define.mode === "edit" ? scenarios.find((s) => s.id === define.scenarioId) : undefined;
  const boxedByOthers = useMemo(
    () => new Set(scenarios.filter((s) => s.id !== editing?.id).flatMap((s) => s.nodes)),
    [scenarios, editing],
  );

  // The canvas selection, which "+ Add selected node" adds; nodes in another
  // scenario are left out.
  const selectedKey = useStore(selectedOf);
  const selection = useMemo(
    () => (selectedKey ? selectedKey.split("\n") : []).filter((id) => !boxedByOthers.has(id)),
    [selectedKey, boxedByOthers],
  );

  const [step, setStep] = useState<number>(define.mode === "edit" ? define.step ?? 1 : 1);
  const [members, setMembers] = useState<string[]>(() =>
    editing ? editing.nodes : define.mode === "new" ? define.nodes ?? [] : [],
  );
  const nodeIds = useMemo(() => nodes.map((n) => n.id), [nodes]);
  const boxed = useMemo(() => new Set([...boxedByOthers, ...members]), [boxedByOthers, members]);
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const labelOf = (id: string) => nodeLabel(byId.get(id), id);
  // A saved scenario's lists as a save keeps them, as the In project tab and
  // the canvas read them (`keptContextOutcomes`, against every saved
  // scenario's box): an outcomes list no save filled yet holds what the
  // scenario feeds.
  const keptOf = (scenario: Scenario) =>
    keptContextOutcomes(scenario, nodeIds, edges, scenarios.flatMap((s) => s.nodes));

  const [lists, setLists] = useState<Record<Shared, string[]> | null>(() =>
    editing ? keptOf(editing) : null,
  );
  // The nodes the shared lists were found from: other nodes find them anew.
  const [listsFor, setListsFor] = useState(() => (editing ? editing.nodes.join() : ""));
  const [color, setColor] = useState(() => editing?.color ?? nextScenarioColor(scenarios));
  const [name, setName] = useState(() => editing?.name ?? nextScenarioName(scenarios));
  const [choice, setChoice] = useState<SetChoice>(() =>
    editing?.set && scenarioSets.some((x) => x.id === editing.set)
      ? { kind: "existing", setId: editing.set }
      : scenarioSets.length > 0
      ? { kind: "existing", setId: scenarioSets[0].id }
      : { kind: "new", name: uniqueSetName(workflowNameRef?.current?.trim() || "Scenario set", scenarioSets) },
  );

  // While it is open the canvas marks the scenario's nodes' context and outcomes.
  useEffect(() => {
    setPreview(presented && lists && step >= 2 ? { context: lists.context, outcomes: lists.outcomes } : null);
  }, [presented, lists, step, setPreview]);
  useEffect(() => () => setPreview(null), [setPreview]);

  const close = () => setDefine(null);

  // What the scenario's own nodes *ids* reach: its context and the nodes it feeds.
  const inferred = (ids: string[]) => inferContextOutcomes(ids, nodeIds, edges, new Set([...boxedByOthers, ...ids]));
  const infer = (ids: string[]) => {
    const found = inferred(ids);
    setLists({ context: found.context, outcomes: found.outcomes });
    setListsFor(ids.join());
  };
  const toReview = () => {
    if (members.length === 0) {
      showToast("Add the nodes unique to this scenario first.", "warning");
      return;
    }
    // Other nodes are inferred anew; going back and on keeps the edits.
    if (!lists || members.join() !== listsFor) infer(members);
    setStep(2);
  };

  const rowsOf = (part: Part) => (part === "nodes" ? members : lists?.[part] ?? []);
  const remove = (part: Part, id: string) => {
    if (part === "nodes") setMembers((now) => now.filter((n) => n !== id));
    else setLists((now) => (now ? { ...now, [part]: now[part].filter((n) => n !== id) } : now));
  };
  // Selected nodes the scenario does not feed, named in the dataflow's order:
  // what to connect before they can be its shared outcomes.
  const notFed = (ids: string[]) => {
    const names = nodeIds.filter((id) => ids.includes(id)).map((id) => `"${labelOf(id)}"`);
    const named = names.length > 1 ? `${names.slice(0, -1).join(", ")} or ${names[names.length - 1]}` : names[0];
    const scenario = name.trim() || editing?.name || nextScenarioName(scenarios);
    return `"${scenario}" does not feed ${named}: connect ${names.length > 1 ? "them" : named} downstream of its nodes on the canvas first.`;
  };
  // In the dataflow's order. A node in a scenario is left out, and so, from
  // the shared outcomes, is a node the scenario does not feed, which a save
  // would drop (`keptContextOutcomes`): with none left, a toast says why.
  const addSelected = (part: Part) => {
    const outside = selection.filter((id) => !boxed.has(id));
    const fed = part === "outcomes" ? new Set(inferred(members).outcomes) : null;
    const picked = fed ? outside.filter((id) => fed.has(id)) : outside;
    if (picked.length === 0) {
      showToast(outside.length === 0 ? "Select a node outside every scenario on the canvas first." : notFed(outside), "warning");
      return;
    }
    const merged = (now: string[]) => {
      const keep = new Set([...now, ...picked]);
      return nodeIds.filter((id) => keep.has(id));
    };
    if (part === "nodes") setMembers(merged);
    else setLists((now) => (now ? { ...now, [part]: merged(now[part]) } : now));
  };

  const setId = choice.kind === "existing" ? choice.setId : null;
  const others = scenarios.filter((s) => setId && s.set === setId && s.id !== editing?.id);
  const inSet = (part: Shared) => new Set(others.flatMap((s) => keptOf(s)[part]));

  // No two scenarios of a set share a name; a new set has none yet.
  const nameProblem = scenarioNameProblem(scenarios, scenarioSets, setId, name, editing?.id);
  // No two sets of a dataflow share a name either.
  const setProblem = choice.kind === "new" ? setNameProblem(scenarioSets, choice.name) : null;

  const save = () => {
    if (!lists) return;
    const scenarioName = name.trim();
    if (!scenarioName) {
      showToast("Give the scenario a name.", "warning");
      return;
    }
    if (nameProblem) {
      showToast(nameProblem, "warning");
      return;
    }
    if (setProblem) {
      showToast(setProblem, "warning");
      return;
    }
    let sets = scenarioSets;
    let target: string;
    // The scenario's id: a new set's comes from it.
    const scenarioId = editing ? editing.id : uuid();
    if (choice.kind === "new") {
      target = newSetId(scenarioId, scenarioSets.map((s) => s.id));
      sets = [...scenarioSets, { id: target, name: choice.name.trim() }];
    } else {
      target = choice.setId;
    }
    if (editing) {
      const next = scenarios.map((s) =>
        s.id === editing.id
          ? { ...s, name: scenarioName, color, nodes: [...members], set: target, context: lists.context, outcomes: lists.outcomes }
          : s,
      );
      // A set its last scenario left goes with it.
      const left = editing.set && editing.set !== target && !next.some((s) => s.set === editing.set);
      setScenarios(next, left ? sets.filter((x) => x.id !== editing.set) : sets);
      showToast(`Saved "${scenarioName}".`, "success");
      close();
      return;
    }
    const scenario: Scenario = {
      id: scenarioId,
      name: scenarioName,
      color,
      nodes: [...members],
      set: target,
      context: lists.context,
      outcomes: lists.outcomes,
    };
    setScenarios([...scenarios, scenario], sets);
    showToast(`Saved "${scenarioName}" in the scenario set "${sets.find((s) => s.id === target)?.name}".`, "success");
    close();
  };

  const nodeRows = (ids: string[], part: Part) => (
    <ul className={styles.rows}>
      {ids.map((id) => (
        <li key={id} className={styles.row} data-node={id}>
          <span className={styles.rowLabel}>{labelOf(id)}</span>
          <button
            type="button"
            className={styles.remove}
            aria-label={`Remove ${labelOf(id)}`}
            data-tooltip={`Remove ${labelOf(id)}`}
            onClick={() => remove(part, id)}
          >
            <FontAwesomeIcon icon={faXmark} aria-hidden />
          </button>
        </li>
      ))}
    </ul>
  );

  // The three lists look and work alike: rows with ×, then + Add selected node.
  const list = (part: Part, title: string, hint: string) => {
    const rows = rowsOf(part);
    const already = part === "nodes" ? null : inSet(part);
    const groups =
      already && setId && others.length > 0
        ? [
            { label: "Already in the set", ids: rows.filter((id) => already.has(id)) },
            { label: "New to the set", ids: rows.filter((id) => !already.has(id)) },
          ]
        : [{ label: null, ids: rows }];
    return (
      <section className={styles.part} aria-label={title} data-testid={`scenario-define-${part}`}>
        <h3 className={`${modal.fieldLabel} ${styles.flush}`}>{title}</h3>
        <p className={`${modal.hint} ${styles.flush}`}>{hint}</p>
        {rows.length === 0 && <p className={styles.empty}>None</p>}
        {groups.map(
          (g) =>
            g.ids.length > 0 && (
              <div key={g.label ?? "all"} className={styles.group}>
                {g.label && <div className={styles.groupLabel}>{g.label}</div>}
                {nodeRows(g.ids, part)}
              </div>
            ),
        )}
        <button type="button" className={`${modal.ghostBtn} ${styles.addButton}`} onClick={() => addSelected(part)}>
          + Add selected node
        </button>
      </section>
    );
  };

  const footer = (
    <footer className={styles.footer}>
      <button type="button" className={modal.ghostBtn} onClick={close}>
        Cancel
      </button>
      {step > 1 && (
        <button type="button" className={modal.ghostBtn} onClick={() => setStep(step - 1)}>
          Back
        </button>
      )}
      {step === 1 && (
        <button type="button" className={modal.primaryBtn} onClick={toReview} disabled={members.length === 0}>
          Next: shared context & outcomes
        </button>
      )}
      {step === 2 && (
        <button type="button" className={editing ? modal.ghostBtn : modal.primaryBtn} onClick={() => setStep(3)}>
          Next: name & set
        </button>
      )}
      {(step === 3 || (editing && step === 2)) && (
        <button
          type="button"
          className={modal.primaryBtn}
          onClick={save}
          disabled={!!nameProblem || !!setProblem}
          data-testid="scenario-define-save"
        >
          {editing ? "Save" : "Save scenario"}
        </button>
      )}
    </footer>
  );

  return (
    <HeaderDrawer
      presented={presented}
      onRequestClose={close}
      onExitComplete={onExitComplete}
      title={editing ? `Edit scenario: ${editing.name}` : "Define scenario"}
      titleId="scenario-define-title"
      name="scenario-define"
      wide={false}
      beside
      footer={footer}
      testId="scenario-define-panel"
    >
      <div className={styles.content}>
        <ol className={styles.steps} aria-label="Steps">
          {STEPS.map((label, index) => {
            const n = index + 1;
            const state = n < step ? "done" : n === step ? "current" : "todo";
            return (
              <li key={label} className={styles.step} data-state={state} aria-current={state === "current" ? "step" : undefined}>
                <span className={styles.stepMark}>{state === "done" ? "✓" : n}</span>
                {label}
              </li>
            );
          })}
        </ol>

        {step === 1 &&
          list(
            "nodes",
            "Scenario-specific nodes",
            "The nodes this scenario changes. Select them on the canvas and add them.",
          )}

        {step === 2 && (
          <>
            <p className={styles.lead}>
              {editing ? "The scenario's shared context and outcomes, for its " : "Curio followed the links from "}
              <b>
                {members.length} scenario node{members.length === 1 ? "" : "s"}
              </b>
              . Check {editing ? "them" : "what it found"}: remove what is not part of the comparison, or select a node
              on the canvas and add it.
            </p>
            {list("context", "Shared context", "The nodes upstream it reads, the same in every scenario.")}
            {list("outcomes", "Shared outcomes", "The nodes downstream the scenarios are compared on.")}
            <button type="button" className={styles.link} onClick={() => infer(members)}>
              Start again from what Curio found
            </button>
          </>
        )}

        {step === 3 && (
          <>
            <label className={modal.field}>
              <span className={modal.fieldLabel}>Scenario name</span>
              <input
                className={modal.input}
                value={name}
                onChange={(e) => setName(e.target.value)}
                data-testid="scenario-define-name"
                aria-invalid={nameProblem ? true : undefined}
                aria-describedby={nameProblem ? "scenario-define-name-problem" : undefined}
              />
              {nameProblem && (
                <span className={styles.problem} id="scenario-define-name-problem" role="alert">
                  {nameProblem}
                </span>
              )}
            </label>
            <label className={`${modal.field} ${styles.colorField}`}>
              <span className={modal.fieldLabel}>Color</span>
              <input
                type="color"
                value={color}
                onChange={(e) => setColor(e.target.value)}
                data-testid="scenario-define-color"
              />
            </label>
            <fieldset className={styles.choices}>
              <legend className={styles.question}>Which scenario set does it belong to?</legend>
              <p className={`${modal.hint} ${styles.flush}`}>
                A scenario set holds the scenarios that answer one question. They are compared on the same context and
                outcomes; scenarios of different sets never mix.
              </p>
              {scenarioSets.map((s) => {
                const its = scenarios.filter((x) => x.set === s.id);
                const on = choice.kind === "existing" && choice.setId === s.id;
                return (
                  <label key={s.id} className={styles.choice} data-on={on}>
                    <input
                      type="radio"
                      name="scenario-set"
                      checked={on}
                      onChange={() => setChoice({ kind: "existing", setId: s.id })}
                    />
                    <span className={styles.choiceText}>
                      <b>{s.name}</b>
                      <span className={styles.dots}>
                        {its.map((x) => (
                          <span key={x.id} className={styles.member}>
                            <span className={styles.dot} style={{ background: x.color }} />
                            {x.name}
                          </span>
                        ))}
                      </span>
                    </span>
                  </label>
                );
              })}
              <label className={styles.choice} data-on={choice.kind === "new"}>
                <input
                  type="radio"
                  name="scenario-set"
                  checked={choice.kind === "new"}
                  onChange={() => setChoice({ kind: "new", name: uniqueSetName(workflowNameRef?.current?.trim() || "Scenario set", scenarioSets) })}
                />
                <span className={styles.choiceText}>
                  <b>Create a new scenario set</b>
                  {choice.kind === "new" && (
                    <input
                      className={modal.input}
                      aria-label="New scenario set name"
                      value={choice.name}
                      onChange={(e) => setChoice({ kind: "new", name: e.target.value })}
                      data-testid="scenario-define-set-name"
                      aria-invalid={setProblem ? true : undefined}
                    />
                  )}
                  {choice.kind === "new" && setProblem && (
                    <span className={styles.problem} role="alert">
                      {setProblem}
                    </span>
                  )}
                </span>
              </label>
            </fieldset>
          </>
        )}
      </div>
    </HeaderDrawer>
  );
}
