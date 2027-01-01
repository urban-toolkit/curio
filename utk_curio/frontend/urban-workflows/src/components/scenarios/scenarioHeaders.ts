import { createContext } from "react";
import type { ReactFlowState, Rect } from "reactflow";
import type { ScenarioCanvasView } from "../../utils/scenarios/scenarioCanvasView";
import { scenarioHeaders } from "./ScenarioLayers";

/** Where the scenarios' headers stand around the nodes as React Flow has them, in canvas units. */
export type HeadersOf = (internals: ReactFlowState["nodeInternals"]) => readonly Rect[];

const NONE: readonly Rect[] = [];

/** The canvas's headers, for what must keep clear of them, since they are drawn
 *  over the nodes: a name over a chart or a map (NodeCaption). */
export const ScenarioHeadersContext = createContext<HeadersOf>(() => NONE);

/** The headers of what *view* shows now, worked out again only once it or a node has changed. */
export function scenarioHeadersOf(view: () => ScenarioCanvasView<any, any>): HeadersOf {
  let last: { view: unknown; internals: unknown; headers: readonly Rect[] } | null = null;
  return (internals) => {
    const now = view();
    if (last?.view !== now || last.internals !== internals) {
      last = { view: now, internals, headers: scenarioHeaders(now, internals) };
    }
    return last.headers;
  };
}
