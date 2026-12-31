/**
 * The writers of nodes whose code is their state, by node id.
 *
 * A node whose behavior keeps its state in its code (a Map Editor node, whose
 * code is its edit list) makes each change to that code its own way: the
 * entry in its Provenance drawer, the stale marks on the nodes below it, the
 * dataflow left Unsaved. It registers that writer here while it is on the
 * canvas, so code written from outside the node, an agent's applied change
 * (`applyNodeContent`), is made the way the node makes its own changes.
 */

/** Writes *code* into the node, as a change made by *author*, which names its entry. */
export type NodeCodeWriter = (code: string, author: string) => void;

const writers = new Map<string, NodeCodeWriter>();

/** Registers *writer* for *nodeId*; the function it returns takes it off again. */
export function registerNodeCodeWriter(nodeId: string, writer: NodeCodeWriter): () => void {
  writers.set(nodeId, writer);
  return () => {
    if (writers.get(nodeId) === writer) writers.delete(nodeId);
  };
}

/** The writer *nodeId*'s behavior registered, if any. */
export function nodeCodeWriter(nodeId: string): NodeCodeWriter | undefined {
  return writers.get(nodeId);
}

let codeWrites = 0;

/**
 * *code* as a node's data holds it for the node's editor, when something
 * other than the editor writes it: `defaultCode`, and a mark, a higher number
 * at each write. The editor takes a `defaultCode` that changes. Code written
 * again just as it was, an edit made again after its Undo or a dataset
 * dropped again after Ctrl+Z, changes the mark alone (`NodeEditor`).
 *
 * *over*, given, is the code *code* was rewritten from, as the node's editor
 * held it. Typing reaches the dataflow's doc from the editor, so the doc's
 * writer knows a node's code only as something last wrote it: with *over* it
 * lands the rewrite in the change that made it (`useDataflowDoc`).
 */
export function writtenCode(
  code: string, over?: string,
): { defaultCode: string; codeWrite: number; codeOver?: { code: string; over: string } } {
  codeWrites += 1;
  return { defaultCode: code, codeWrite: codeWrites, codeOver: over === undefined ? undefined : { code, over } };
}
