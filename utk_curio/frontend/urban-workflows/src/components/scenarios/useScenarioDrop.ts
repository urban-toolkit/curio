import { useCallback, useMemo, useRef } from "react";
import { useReactFlow } from "reactflow";
import { v4 as uuid } from "uuid";

import { useCode } from "../../hook/useCode";
import { hostedGuestSignInNote, useHostedGuest } from "../apiSettings/useHostedGuest";
import { useFlowContext } from "../../providers/FlowProvider";
import { useToastContext, type ToastVariant } from "../../providers/ToastProvider";
import { refreshPackageRegistry } from "../../registry/packageRegistryBootstrap";
import { setCurrentProjectPackages } from "../../registry/projectPackagesStore";
import { buildDatasetLoaderNodeOptions } from "../../services/datasetCatalog";
import { runsApi, type RunStatus } from "../../services/runs/runsApi";
import { serverWroteEnd, startOnceItEnds } from "../../services/runs/runStarts";
import { scenarioCatalogApi, type ScenarioCopyPlan, type ScenarioDragPayload } from "../../services/scenarioCatalog";
import { TrillGenerator } from "../../TrillGenerator";
import { restoredByNode, restoredOutputs, withOutputs } from "../../utils/restoredOutputs";
import {
  alreadyInCopy,
  dropGraph,
  loaderNodes,
  planScenarioDrop,
  presentInCopy,
} from "../../utils/scenarios/scenarioDrop";
import { liveScenarios } from "../../utils/scenarios/scenarioParts";

/** What a scenario drop added. */
export interface DroppedScenario {
  /** The ids of the nodes the drop added. */
  nodes: string[];
  /** The id of the scenario it added. */
  scenario: string;
  /** The id of its set here: the copy it made or joined. */
  set: string;
}

/** "A", "A and B", "A, B and C". */
function listed(labels: string[]): string {
  return labels.length < 2 ? labels.join("") : `${labels.slice(0, -1).join(", ")} and ${labels[labels.length - 1]}`;
}

/** What a message calls the scenario a plan drops. */
function dragged(plan: ScenarioCopyPlan): string {
  return `"${plan.scenario.name}"`;
}

/**
 * Run the context nodes the plan lists to run (`toRun`) on the server, in the
 * scenario's own project, whose run saves their outputs there, and follow the
 * run to its end. A start refused for a run already going in that project
 * waits for that run to end, then starts again, as the canvas's play does
 * (`startOnceItEnds`). Resolves to why the outputs were not made, or null
 * once the run succeeded.
 */
async function runContext(
  plan: ScenarioCopyPlan,
  showToast: (message: string, variant?: ToastVariant) => void,
): Promise<string | null> {
  const nodes = `${listed(plan.toRun.map((node) => node.label))} in ${plan.project.name}`;
  showToast(`Running ${nodes} for ${dragged(plan)}`, "info");
  const waitOut = async (running: string): Promise<boolean> => {
    showToast(`${plan.project.name} is already running: ${dragged(plan)} waits for that run to end.`, "info");
    try {
      await runsApi.follow(running, () => undefined, undefined, plan.project.id);
    } catch {
      // Its record says below whether it ended.
    }
    return serverWroteEnd(running);
  };
  let runId: string;
  try {
    runId = (await startOnceItEnds(plan.project.id, { targets: plan.toRun.map((node) => node.nodeId) }, waitOut)).id;
  } catch (err: any) {
    return `${nodes} could not run: ${err?.message || "the run did not start."}`;
  }
  let ended = null as RunStatus | null;
  const errors: string[] = [];
  await runsApi.follow(runId, (event) => {
    if (event.kind === "step_finished" && event.status === "error" && event.stderrTail) {
      errors.push(event.stderrTail.trim());
    } else if (event.kind === "run_finished") {
      ended = event.status;
    }
  }, undefined, plan.project.id);
  if (ended === "succeeded") return null;
  return `${nodes} did not run${errors.length > 0 ? `: ${errors.join(" ")}` : "."}`;
}

/**
 * A scenario dragged from the Scenario Catalog onto this canvas (#662),
 * arriving collapsed: the first of its set makes the set's copy here, a later
 * one joins it (`planScenarioDrop`), and one the copy holds already is refused.
 *
 * The server says what the drop copies and whether it can (a package that
 * cannot be added, a context only the browser can make, one of Curio's
 * dataflows with no saved output, which no account runs); a context node with
 * no saved output runs first on the server, in the scenario's project, and
 * the server is asked again; the canvas picks the copies' ids; the server then
 * adds the packages and copies the saved outputs to those ids; and the canvas
 * loads the copies the way Duplicate selection does, with the copied outputs
 * restored the way opening a project restores them, and adds the scenario to
 * its set. Nothing is added unless all of it can be.
 *
 * Resolves to what it added, null when the drop is refused.
 */
export function useScenarioDrop() {
  const {
    scenarios: saved,
    scenarioSets,
    nodes,
    setScenarios,
    setOutputs,
    hydrateRestoredOutputs,
    markDirty,
    ensureProjectId,
    workflowNameRef,
    workflowGoal,
  } = useFlowContext();
  const scenarios = useMemo(() => liveScenarios(saved, nodes), [saved, nodes]);
  // Read once the drop's run has ended, which can be long after the drop.
  const scenariosRef = useRef(scenarios);
  scenariosRef.current = scenarios;
  const setsRef = useRef(scenarioSets);
  setsRef.current = scenarioSets;
  const { loadTrill } = useCode();
  const reactFlow = useReactFlow();
  const { showToast } = useToastContext();
  const hostedGuest = useHostedGuest();

  return useCallback(
    async (payload: ScenarioDragPayload, at: { x: number; y: number }): Promise<DroppedScenario | null> => {
      // A hosted guest adds no scenario: a drop runs the scenario's context on
      // the server, which a guest's runs never do. It is told to sign in
      // before anything is made, a dataflow included.
      if (hostedGuest) {
        showToast(hostedGuestSignInNote("add scenarios"), "warning");
        return null;
      }
      const target = await ensureProjectId();
      if (!target) {
        showToast("Save this dataflow first, then drag the scenario again.", "warning");
        return null;
      }
      const from = { projectId: payload.projectId, setId: payload.setId, scenarioId: payload.scenarioId, name: payload.name };
      const refused = alreadyInCopy(from, scenariosRef.current, setsRef.current ?? []);
      if (refused) {
        showToast(refused, "warning");
        return null;
      }
      try {
        const present = () => presentInCopy(from, scenariosRef.current, setsRef.current ?? []);
        let plan = await scenarioCatalogApi.getCopyPlan(payload, target, present());
        if (plan.problems.length === 0 && plan.toRun.length > 0) {
          const failed = await runContext(plan, showToast);
          if (failed) {
            showToast(failed, "error");
            return null;
          }
          plan = await scenarioCatalogApi.getCopyPlan(payload, target, present());
        }
        if (plan.problems.length > 0) {
          showToast(plan.problems.join(" "), "error");
          return null;
        }
        if (plan.toRun.length > 0) {
          showToast(
            `${listed(plan.toRun.map((node) => node.label))} in ${plan.project.name} has no saved output after its run: `
              + `drag ${dragged(plan)} again.`,
            "error",
          );
          return null;
        }
        const scenarios = scenariosRef.current;
        const live = TrillGenerator.generateTrill(
          reactFlow.getNodes(), reactFlow.getEdges(), workflowNameRef.current, workflowGoal,
        );
        const sets = setsRef.current ?? [];
        const drop = planScenarioDrop(plan, live.dataflow, scenarios, sets, { newId: uuid, at });
        if ("error" in drop) {
          showToast(drop.error, "warning");
          return null;
        }
        const copied = await scenarioCatalogApi.copyInto(payload, target, present(), drop.outputs);
        if (copied.added.length > 0) {
          // As the Node Catalog's Add does, and before the nodes that use them
          // are built, so none of them comes up as an unknown kind.
          setCurrentProjectPackages(copied.packages);
          await refreshPackageRegistry();
        }
        const graph = dropGraph(drop, loaderNodes(drop.loaders, copied.datasets, buildDatasetLoaderNodeOptions));
        // No load fit: it frames the nodes React Flow measures, and the box is
        // not one and its members are hidden, so it framed the context alone
        // and left the box out of view. The canvas brings the box into sight
        // once it is drawn (#769).
        const loaded = loadTrill(
          { dataflow: { ...live.dataflow, nodes: graph.nodes, edges: graph.edges } },
          "none",
          undefined,
          restoredByNode(copied.outputs),
          { fit: false },
        );
        if (copied.outputs.length > 0) {
          const outputs = restoredOutputs(copied.outputs);
          setOutputs((prev) => withOutputs(prev, outputs));
          hydrateRestoredOutputs(outputs, loaded.edges);
        }
        setScenarios(drop.scenarios, drop.sets);
        markDirty();
        const added = copied.added.length > 0 ? ` Added ${copied.added.join(", ")} to this project.` : "";
        const into = drop.made
          ? `as the scenario set "${drop.set.name}"`
          : `to the scenario set "${drop.set.name}"`;
        showToast(`Added ${dragged(plan)} from ${plan.project.name} ${into}.${added}`, "success");
        const before = new Set(live.dataflow.nodes.map((node: { id: string }) => node.id));
        return {
          nodes: graph.nodes.map((node) => node.id).filter((id) => !before.has(id)),
          scenario: drop.scenario.id,
          set: drop.set.id,
        };
      } catch (err: any) {
        showToast(err?.message || "The scenario could not be added.", "error");
        return null;
      }
    },
    [
      ensureProjectId, showToast, hostedGuest, reactFlow, workflowNameRef, workflowGoal, loadTrill,
      setOutputs, hydrateRestoredOutputs, setScenarios, markDirty,
    ],
  );
}
