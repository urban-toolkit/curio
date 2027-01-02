import type { PortDraft, Category, Engine, Editor, TemplateDraft } from "../services/packages";
import { factoryUiMakeId } from "../services/packages";
import type { NodeDescriptor } from "../registry/types";
import { canvasTemplateLabelFromNode } from "./palettePackageFactoryDraft";

/** The most characters of a summary, as a manifest takes it (`MAX_SUMMARY` in
 *  the backend's `packages/domain/manifest.py`). */
export const MAX_SUMMARY = 80;

/** Per-canvas-node kind configuration (palette edit / Save As). */
export interface CanvasTemplateConfig {
  label: string;
  category: Category;
  engine: Engine;
  editor: Editor;
  description: string;
  /** What the node says it does while the canvas is zoomed out, "" for
   *  nothing. Absent while it says what its template does (`nodeSummary`). */
  summary?: string;
  hasCode: boolean;
  hasWidgets: boolean;
  hasGrammar: boolean;
  hasProvenance: boolean;
  inputPorts: PortDraft[];
  outputPorts: PortDraft[];
  /** The file and the code the node had as its settings were opened. A save
   *  reads neither: the node's code may have changed since, and its file is
   *  named in the package it goes into (`palettePackageFactoryDraft`). */
  sourceFilename: string;
  sourceCode: string;
}

/** The language *desc*'s code is in, which its template declares. */
export function engineOf(desc: NodeDescriptor): Engine {
  return desc.engine ?? (desc.editor === "grammar" ? "javascript" : "python");
}

export function portDefToDraft(
  ports: NodeDescriptor["inputPorts"],
): PortDraft[] {
  if (!ports.length) return [];
  return ports.map((p) => ({
    id: factoryUiMakeId(),
    types: [...p.types],
    cardinality: String(p.cardinality ?? "1"),
  }));
}

function defaultSourceFilename(desc: NodeDescriptor): string {
  // Blank when the descriptor names no file.
  return desc.package?.source?.split("/").pop()?.trim() ?? "";
}

export function canvasTemplateConfigFromDescriptor(
  desc: NodeDescriptor,
  node: { id: string; data: object },
  templateCode = ""
): CanvasTemplateConfig {
  const stored = readCanvasTemplateConfig(node);
  const label = canvasTemplateLabelFromNode(node, desc);
  const hasCode = desc.hasCode;
  const hasGrammar = desc.hasGrammar;
  const base: CanvasTemplateConfig = {
    label,
    category: desc.category as Category,
    engine: engineOf(desc),
    editor: desc.editor,
    description: desc.description ?? "",
    hasCode,
    hasWidgets: desc.hasWidgets,
    hasGrammar,
    hasProvenance: desc.hasProvenance ?? true,
    inputPorts: portDefToDraft(desc.inputPorts),
    outputPorts: portDefToDraft(desc.outputPorts),
    sourceFilename: defaultSourceFilename(desc),
    sourceCode: templateCode,
  };
  if (!stored) return base;
  return {
    ...base,
    ...stored,
    // The node's title is its one name, which its header changes too: the
    // stored label counts for a node that has none.
    label: canvasTemplateLabelFromNode(node, { ...desc, label: stored.label?.trim() || desc.label }),
    // An emptied list of ports stays empty.
    inputPorts: stored.inputPorts ?? base.inputPorts,
    outputPorts: stored.outputPorts ?? base.outputPorts,
    sourceFilename: base.sourceFilename,
    sourceCode: base.sourceCode,
  };
}

export function readCanvasTemplateConfig(node: { data: object }): Partial<CanvasTemplateConfig> | null {
  const raw = (node.data as { packageTemplateConfig?: unknown })?.packageTemplateConfig;
  if (!raw || typeof raw !== "object") return null;
  return raw as Partial<CanvasTemplateConfig>;
}

/** What the node of *data* says it does, zoomed out: its own text from Node
 *  settings, else its template's. */
export function nodeSummary(data: object, desc: Pick<NodeDescriptor, "summary"> | undefined): string | undefined {
  return (readCanvasTemplateConfig({ data })?.summary ?? desc?.summary)?.trim() || undefined;
}

export function applyCanvasTemplateConfigToTemplateDraft(
  draft: TemplateDraft,
  config: CanvasTemplateConfig | Partial<CanvasTemplateConfig> | null,
  labelOverride?: string,
): TemplateDraft {
  if (!config) {
    if (labelOverride?.trim()) return { ...draft, label: labelOverride.trim() };
    return draft;
  }
  const { summary: templates, ...rest } = draft;
  const summary = (config.summary ?? templates)?.trim();
  return {
    ...rest,
    ...(summary ? { summary } : {}),
    label: labelOverride?.trim() || config.label?.trim() || draft.label,
    category: (config.category as Category) ?? draft.category,
    engine: (config.engine as Engine) ?? draft.engine,
    editor: (config.editor as Editor) ?? draft.editor,
    description: config.description ?? draft.description,
    hasCode: config.hasCode ?? draft.hasCode,
    hasWidgets: config.hasWidgets ?? draft.hasWidgets,
    hasGrammar: config.hasGrammar ?? draft.hasGrammar,
    inputPorts: config.inputPorts ?? draft.inputPorts,
    outputPorts: config.outputPorts ?? draft.outputPorts,
  };
}

export function resolveEditorTabFlags(
  desc: NodeDescriptor,
  config: Partial<CanvasTemplateConfig> | null | undefined,
): {
  code: boolean;
  grammar: boolean;
  widgets: boolean;
  provenance: boolean;
} {
  // A node whose document runs holds that document and no code, whatever its
  // settings say.
  const code = desc.document ? false : config?.hasCode ?? desc.hasCode;
  const grammar = desc.document ? true : config?.hasGrammar ?? desc.hasGrammar;
  const widgets = config?.hasWidgets ?? desc.hasWidgets;
  return {
    code,
    grammar,
    widgets,
    provenance: config?.hasProvenance ?? desc.hasProvenance ?? true,
  };
}

/**
 * The tab a node's editor should open on.
 *
 * NodeEditor used to hardcode `"code"`. Grammar-only kinds (autk-grammar and
 * vis-vega both declare `hasCode: false`) render no code pane, so that left NO
 * pane active on mount and the grammar editor mounted inside a `display: none`
 * Bootstrap tab (#157).
 *
 * Order follows the tab strip, so the first tab the user can actually see is the
 * one that opens. `"output"` is the last resort: every node has an output pane.
 * A node whose template opens on its controls (`opensOnControls`), and whose
 * code or spec reads one of its widgets, opens on its Widgets tab instead. A node with
 * neither code nor a spec opens on what it shows, when it shows something, its
 * widgets a tab away: Simple View opens on its cards.
 */
export function resolveInitialEditorTab(flags: {
  code: boolean;
  grammar: boolean;
  widgets: boolean;
  /** The template opens on its controls, on its Widgets tab, and the node's
   * code or spec reads one of its widgets (`opensOnControls`). */
  widgetsFirst?: boolean;
  /** The node has an output pane: a chart, a map, or what its behavior draws. */
  output?: boolean;
}): "code" | "grammar" | "widgets" | "output" {
  if (flags.widgets && flags.widgetsFirst) return "widgets";
  if (flags.code) return "code";
  if (flags.grammar) return "grammar";
  if (flags.output) return "output";
  if (flags.widgets) return "widgets";
  return "output";
}
