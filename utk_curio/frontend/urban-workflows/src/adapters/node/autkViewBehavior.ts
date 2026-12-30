/**
 * The Autark node as the canvas registers it (registry/builtinBehaviors):
 * autkGrammarBehavior's hook, with the selection tags on the node emptied
 * each time a run has drawn it (#884), but those whose selection it put back.
 *
 * A run draws the node's map or plot anew, and a pick or a brush of rows made
 * in it does not come back: autk-grammar lights again only the rows a Data
 * Pool flags in its input and the rows a linked chart selects. A node reading
 * one of its tags would otherwise go on reading a pick the node no longer
 * shows. The map tiles its tags hold do come back, as a point selection of a
 * Vega-Lite chart does (hook/useVega), so those tags stay
 * (autkTileSelection `tilesPutBack`).
 */
import { useCallback, useEffect, useRef } from 'react';
import { getCurrentProjectId } from '../../registry/projectPackagesStore';
import type { NodeBehaviorHook } from '../../registry/types';
import { useAgentsDataflowId } from '../../providers/agents/useAgentsDataflowId';
import { useCollab } from '../../providers/CollaborationProvider';
import { surelyWatches } from '../../providers/collab/participants';
import { useFlowContext } from '../../providers/FlowProvider';
import { useAutkGrammarBehavior, type AutkBehaviorOptions } from './autkGrammarBehavior';

export const useAutkViewBehavior: NodeBehaviorHook = (data, nodeState) => {
  const { clearSelectionTagsOf, viewerMode, dashboardOn, ownedByCurio } = useFlowContext();
  const clearRef = useRef(clearSelectionTagsOf);
  clearRef.current = clearSelectionTagsOf;
  // A draw that ends after the node left the page empties nothing: a node of
  // the same id may be on the canvas by then (a dataflow opened again in place).
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // A run says which tags keep what they hold, as it draws or as it ends. One
  // that says nothing of them empties them all once it has ended.
  const saidRef = useRef(0);
  const onTagsKept = useCallback<NonNullable<AutkBehaviorOptions['onTagsKept']>>((kept, told) => {
    saidRef.current += 1;
    if (kept === null || !mountedRef.current) return;
    if (kept.length > 0) clearRef.current?.(data.nodeId, kept, told);
    else clearRef.current?.(data.nodeId);
  }, [data.nodeId]);
  // On a watched canvas, the dataflow its link opened, which keeps nothing of
  // it. Its runs say which step made what they store, and, once the tab is
  // known to watch, which document they load, so the server can answer with the
  // stored result, and tell whether anything changed above a node. A hosted
  // guest's runs on one of Curio's say it too: they run in the page as well.
  const opened = viewerMode === 'shared' && !dashboardOn ? getCurrentProjectId() : null;
  const collab = useCollab();
  const watched = !!opened && surelyWatches(viewerMode, collab, ownedByCurio);
  const behavior = useAutkGrammarBehavior(data, nodeState, {
    onTagsKept, dataflowId: useAgentsDataflowId() ?? opened, watched,
    namesItsLoad: watched || (!!ownedByCurio && !dashboardOn),
  });

  const { applyGrammar } = behavior;
  if (!applyGrammar) return behavior;
  return {
    ...behavior,
    applyGrammar: async (spec: string) => {
      const said = saidRef.current;
      await applyGrammar(spec);
      if (mountedRef.current && saidRef.current === said) clearRef.current?.(data.nodeId);
    },
  };
};
// Its document calls a table with no name by its place in the input, among a Data Pool's tabs.
useAutkViewBehavior.byTabs = 'each';
