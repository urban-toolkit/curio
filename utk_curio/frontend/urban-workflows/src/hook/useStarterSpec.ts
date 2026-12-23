import { useEffect, useRef, useState } from "react";
import type { GrammarInput } from "../utils/grammarInput";
import { isEmptySpecBuffer } from "../utils/starterSpec";

/**
 * A starter spec chosen from the arriving input, for an editor that is still
 * empty. The Vega-Lite and Autark nodes fill themselves this one way; only the
 * ladder that picks the spec is each node's own.
 *
 * Deliberately narrow:
 * - only while the editor is empty now, typing included, so it never replaces
 *   something the user has started;
 * - only once per node per session;
 * - only after an input has actually arrived: an edge alone carries no schema;
 * - never over something written into the node from outside (`data.defaultCode`:
 *   an agent's write, a dataset drop), and it steps aside when one lands later;
 * - never for a node that opens with a starter its package ships
 *   (`enabled: false`, registry/packageStarter), which the input can reach
 *   before the starter does.
 *
 * It never runs the node. `useMonacoExternalValue` no-ops when the value is
 * unchanged, so offering it again is safe for the cursor and undo stack.
 * A run that reaches the node while its starter is being chosen (`choosing`:
 * from the render its input lands in until the editor holds the starter, or
 * there is none for that input) draws that starter (`NodeEditor`).
 *
 * Nor is it the node's code: the behavior hands it on as a starter
 * (`defaultValueIsStarter`), which the dataflow's doc does not take until
 * someone edits it (`components/editing/useYMonacoBinding`). So an agent's
 * write, Solve's among them, still lands in the node, and this steps aside.
 */
export function useStarterSpec(opts: {
  input: unknown;
  /** What the editor holds now. */
  buffer: string | null | undefined;
  /** What was written into the node from outside, if anything. */
  written: string | null | undefined;
  /** False for a node that opens with its package's starter instead. */
  enabled?: boolean;
  /** Read the input, from the preview where that is enough. */
  read: (input: unknown) => Promise<GrammarInput>;
  /** The node's ladder: the spec text for this input, or null. */
  choose: (read: GrammarInput) => string | null;
}): { starter: string | undefined; choosing: boolean } {
  const { input, buffer, written, enabled = true, read, choose } = opts;
  const [generated, setGenerated] = useState<string | null>(null);
  // The input that gave no starter, known by the output it names, if it names
  // one: the ladder has none for it, or it could not be read.
  const named = (input as { path?: unknown } | null | undefined)?.path || input;
  const [nothingFor, setNothingFor] = useState<unknown>(undefined);
  const filledRef = useRef(false);
  const shownRef = useRef(false);
  const writtenElsewhere = !isEmptySpecBuffer(written);
  const editorIsEmpty = isEmptySpecBuffer(buffer);
  const bufferIsEmpty = editorIsEmpty && generated == null;
  const hasInput = input != null && input !== "";
  if (generated != null && !editorIsEmpty) shownRef.current = true;
  // Worked out as the node renders: its input and a run can land in one render.
  const choosing = enabled && !writtenElsewhere && hasInput && editorIsEmpty
    && (generated == null ? nothingFor !== named : !shownRef.current);

  useEffect(() => {
    if (!enabled || filledRef.current || !bufferIsEmpty || writtenElsewhere) return;
    if (!hasInput) return;
    let cancelled = false;
    read(input)
      .then((result) => {
        if (cancelled) return;
        const text = choose(result);
        if (text) {
          filledRef.current = true;
          setGenerated(text);
        } else {
          setNothingFor(named);
        }
      })
      .catch(() => {
        // A default is a convenience. Failing to pick one leaves the editor
        // empty, which is the honest state anyway.
        if (!cancelled) setNothingFor(named);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [input, bufferIsEmpty, writtenElsewhere, enabled]);

  return { starter: !enabled || writtenElsewhere ? undefined : generated ?? undefined, choosing };
}
