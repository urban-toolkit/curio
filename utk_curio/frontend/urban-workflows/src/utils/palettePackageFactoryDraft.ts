import { Node as RFNode } from "reactflow";
import type { FunctionTemplatePayload, PackageTemplatePayload, PackagePayload } from "../services/packages/types";
import { isCuriosBehavior } from "../registry/behaviorRegistry";
import { NodeDescriptor } from "../registry/types";
import { NodeTemplateId } from "../registry/types";
import { getOwnersCopies, tryGetNodeDescriptor } from "../registry/nodeRegistry";
import { BUILTIN_PACKAGE_ID } from "../registry/packageKeys";
import { packageStarterName } from "../registry/packageStarter";
import { getFlowNodeCanonicalType } from "./flowNodeCanonicalType";
import { nodeDisplayLabel } from "./nodeDisplayLabel";
import { normalizePortTypes } from "../constants/supportedPortTypes";
import { isInteractionHandle } from "../contracts/interactionEdges";
import { normalizeWidgets } from "./widgets/widgetModel";
import {
  applyCanvasTemplateConfigToTemplateDraft,
  engineOf,
  portDefToDraft,
  readCanvasTemplateConfig,
} from "./canvasTemplateConfig";
import {
  Draft,
  TemplateDraft,
  Category,
  Editor,
  Engine,
  makeDraft,
  factoryUiMakeId,
  STARTER_CODE,
  toApiPayload,
} from "../services/packages/factoryDraft";
import { modelIdsInCode } from "../services/packages/modelCode";

/** Matches `PackageId` segment rules (`PACKAGE_DIR_RE` in `utk_curio.backend.app.packages.domain.package_id`). */
const PACK_ID_SEGMENT_MAX_LEN = 63;

/** Mirrors backend `KIND_ID_RE` (`utk_curio.backend.app.packages.domain.package_id`). */
const TEMPLATE_ID_SEGMENT_MAX_LEN = 63;

const WIZARD_CATEGORIES = new Set<string>(["data", "computation", "vis_grammar", "vis_simple", "flow"]);

export type StartersLookup = (type: NodeTemplateId, custom: boolean) => readonly { name: string; code: string }[];

/**
 * Normalizes arbitrary input into a single valid reverse‑DNS trailing segment (`[a-z][a-z0-9-]{0,62}`).
 * UUID hex without hyphens often starts with `0‑9`; those are prefixed so factory install validates.
 */
export function normalizePackageIdLeaf(raw: string): string {
  let s = String(raw ?? "")
    .toLowerCase()
    .replace(/[^a-z0-9-]/g, "");
  s = s.replace(/-{2,}/g, "-").replace(/^-+/, "").replace(/-+$/, "");
  if (!s.length) {
    s = "palette";
  }
  if (!/^[a-z]/.test(s)) {
    s = `d${s}`;
  }
  if (s.length > PACK_ID_SEGMENT_MAX_LEN) {
    s = s.slice(0, PACK_ID_SEGMENT_MAX_LEN).replace(/-+$/, "");
  }
  if (!s.length || !/^[a-z]/.test(s)) {
    s = "draft";
  }
  return s;
}

export type FactoryInstallEnvelope = Record<string, unknown>;

/**
 * Payload for POST `/api/packages/factory/install`.
 * When `replace` is true the backend **replaces the installed package directory** (`packageId@major`)
 * so the **Packages palette** picks up the new manifest. It does **not** modify nodes on the canvas.
 */
export function buildFactoryInstallEnvelope(draft: Draft, replace?: boolean): FactoryInstallEnvelope {
  const payload = toApiPayload(draft);
  if (replace === undefined || !replace) return { ...payload };
  return { ...payload, replace: true };
}

/** A node's own content, its code or its document, or "" when it has none. */
export function runtimeCodeFromRfNode(node: RFNode<any>): string {
  const { code, defaultCode } = (node?.data ?? {}) as { code?: unknown; defaultCode?: unknown };
  for (const text of [code, defaultCode]) {
    if (typeof text === "string" && text.trim()) return text;
  }
  return "";
}

export function canonicalTemplateSlugForDescriptor(desc: NodeDescriptor): string {
  const id = String(desc.id);
  const m = id.match(/^[^/]+\/([^/@]+)@\d+$/);
  if (m) return m[1];
  return id.toLowerCase().replace(/_/g, "-");
}

/** The ending of a template's source file, by what the file holds: a grammar's
 *  document, the words of a node with no editor (a Note), or code. */
function sourceEnding(editor: Editor, engine: Engine): string {
  if (editor === "grammar") return ".json";
  if (editor === "none") return ".md";
  return engine === "javascript" ? ".js" : ".py";
}

/** The source file of *desc*'s own template, when *templateId* is its id. */
function ownSourceFile(desc: NodeDescriptor, templateId: string): string | undefined {
  return templateId === canonicalTemplateSlugForDescriptor(desc)
    ? desc.package?.source?.split("/").pop()?.trim()
    : undefined;
}

/**
 * The source file of the template *templateId* saved from a node of *desc*:
 * the node's own template's file name when the copy has its id and holds the
 * same kind of text, else one named for the id.
 *
 * Per template, never a constant: `toApiPayload` writes each template's source
 * to `sources/<sourceFilename>`, so two templates of one name kept one file,
 * the later save's. `buildTemplateInstallDraft` checks the name against the
 * rest of the package.
 */
function sourceFilenameFor(desc: NodeDescriptor, templateId: string, editor: Editor, engine: Engine): string {
  const ending = sourceEnding(editor, engine);
  const own = ownSourceFile(desc, templateId);
  return own?.toLowerCase().endsWith(ending) ? own : `${templateId}${ending}`;
}

/** Maps manifest default template paths to dropdown names (see `packageNodeBehavior.tsx`). */
function sourceDisplayName(sourcePath: string | undefined): string | undefined {
  if (!sourcePath) return undefined;
  const basename = sourcePath.split("/").pop() ?? "";
  if (!basename) return undefined;
  const stem = basename.replace(/\.[^.]+$/u, "");
  return stem.replace(/_/g, " ");
}

/** Unique slug within `occupied` (`[a-z][a-z0-9-]…`). */
function forkTemplateSlugAwayFrom(baseSlug: string, occupied: ReadonlyMap<string, unknown>): string {
  for (let n = 0; n < 64; n++) {
    const leaf = normalizePackageIdLeaf(`${factoryUiMakeId()}${n}${baseSlug}`);
    let cand = `${baseSlug}-k-${leaf}`;
    if (cand.length > TEMPLATE_ID_SEGMENT_MAX_LEN) {
      cand = cand.slice(0, TEMPLATE_ID_SEGMENT_MAX_LEN).replace(/-+$/u, "");
    }
    if (cand && /^[a-z][a-z0-9-]*$/u.test(cand) && !occupied.has(cand)) return cand;
  }
  const fallback = `${baseSlug}-k-${normalizePackageIdLeaf(factoryUiMakeId())}`;
  return fallback.length > TEMPLATE_ID_SEGMENT_MAX_LEN
    ? fallback.slice(0, TEMPLATE_ID_SEGMENT_MAX_LEN).replace(/-+$/u, "")
    : fallback;
}

export function descriptorToTemplateDraft(
  desc: NodeDescriptor,
  code: string,
  kindIdOverride?: string,
  labelOverride?: string,
): TemplateDraft {
  const templateId = kindIdOverride ?? canonicalTemplateSlugForDescriptor(desc);
  const engine = engineOf(desc);

  return {
    id: templateId,
    label: labelOverride?.trim() || desc.label || templateId,
    category: desc.category as Category,
    engine,
    editor: desc.editor,
    description: desc.description ?? "",
    hasCode: !!desc.hasCode,
    hasWidgets: !!desc.hasWidgets,
    hasGrammar: !!desc.hasGrammar,
    inputPorts: portDefToDraft(desc.inputPorts),
    outputPorts: portDefToDraft(desc.outputPorts),
    sourceFilename: sourceFilenameFor(desc, templateId, desc.editor, engine),
    sourceCode: code,
    // A copy of a node that loads a dataset loads it too (`loadsData`).
    ...(desc.loadsDataset ? { loadsDataset: true } : {}),
    ...(desc.dataIconRefs ? { dataIconRefs: desc.dataIconRefs } : {}),
    ...(desc.summary ? { summary: desc.summary } : {}),
    ...(desc.opensOnControls ? { opensOnControls: true } : {}),
    ...(desc.iconRef ? { iconRef: desc.iconRef } : {}),
  };
}

export function normalizeTemplateLabel(label: string): string {
  return label.trim().toLowerCase();
}

/** The node's title (its one name); falls back to registry descriptor label. */
export function canvasTemplateLabelFromNode(node: { data: object }, desc: NodeDescriptor): string {
  const raw = (node.data as { title?: unknown })?.title;
  if (typeof raw === "string" && raw.trim()) return raw.trim();
  return desc.label || canonicalTemplateSlugForDescriptor(desc);
}

/**
 * The node's user-facing display name — the same label shown in its canvas
 * header. Single source of truth so the node header and the computed-dataset
 * title it produces never drift apart.
 *
 * The node's title (``data.title``, its one name: utils/nodeTitle.ts), else
 * its registered template's label, else its type in words without the version;
 * a purely numeric ``nodeType`` is a node id, named by its title or itself. The rule is
 * ``nodeDisplayLabel``, which the backend twins, so a run on the server and a
 * save name a node's computed dataset the same way (#775).
 */
export function resolveNodeDisplayLabel(
  data: { nodeType: NodeTemplateId; title?: string | null },
): string {
  const desc = tryGetNodeDescriptor(data.nodeType);
  return nodeDisplayLabel(data.nodeType, data.title, desc?.label);
}

/**
 * The title to persist for a computed dataset when (re)installing it, resolved
 * client-side from the producing node's type so the node name survives
 * publish → uninstall → reinstall (the original manifest is gone by then). The
 * backend uses it with priority over the filename-derived session title.
 *
 * Returns ``undefined`` (send nothing, let the backend fall back) for
 * non-computed datasets, when no producer node type is known, or when the type
 * is a purely numeric id with no node title available on the dataset item.
 */
export function resolveComputedInstallTitle(
  dataset: { origin?: string | null; producerNodeType?: string | null },
): string | undefined {
  if (dataset.origin !== "computed" || !dataset.producerNodeType) return undefined;
  const nodeType = String(dataset.producerNodeType).trim();
  if (!nodeType || /^\d+$/.test(nodeType)) return undefined;
  const label = resolveNodeDisplayLabel({ nodeType: nodeType as NodeTemplateId }).trim();
  return label || undefined;
}

/** The `containerStyle` a template of *desc* declares: a new node's size, and
 *  what it hides. Undefined for one that declares none. */
function containerStyleOf(desc: NodeDescriptor): TemplateDraft["containerStyle"] {
  const { nodeWidth, nodeHeight, noContent, disablePlay } = desc.adapter?.container ?? {};
  const style = { nodeWidth, nodeHeight, noContent, disablePlay };
  return Object.values(style).some((value) => value !== undefined) ? style : undefined;
}

/**
 * What the copy of a node does with its content: the node's own behavior, with
 * what its template declares beside it, so the copy of a chart, a map, a
 * Simple View, a Data Pool, a Map Editor or a Note is one too. A template that
 * names no behavior runs its nodes' code.
 *
 * Every page has the behaviors Curio ships. One a package brings needs that
 * package's script, so only a node saved back into its own package
 * (*intoItsPackage*) keeps it. Any other copy runs its code, and so does the
 * copy of a node whose settings gave it another editor.
 */
function behaviorOfTheCopy(desc: NodeDescriptor, configured: TemplateDraft, intoItsPackage: boolean): Partial<TemplateDraft> {
  const behavior = desc.behavior ?? "code";
  const keeps = configured.editor === desc.editor && (intoItsPackage || isCuriosBehavior(behavior));
  if (!keeps) return { behavior: "code" };
  return {
    behavior,
    grammarId: desc.grammarId,
    view: desc.view,
    starterIsContent: desc.starterIsContent,
    bidirectional: (desc.adapter?.handles ?? []).some((handle) => isInteractionHandle(handle.id)),
    containerStyle: containerStyleOf(desc),
    // The template's own: the node's settings hide the tab on this canvas alone.
    hasProvenance: desc.hasProvenance,
  };
}

/** Whether *draft* is a node whose Python code runs, which a new one opens
 *  with starter code when it was saved with none. */
function runsPython(draft: TemplateDraft): boolean {
  return draft.behavior === "code" && draft.engine === "python" && (draft.editor === "code" || draft.editor === "widgets");
}

function templateDraftFromCanvasNode(
  node: RFNode<any>,
  desc: NodeDescriptor,
  kindIdOverride: string,
  intoItsPackage: boolean,
): TemplateDraft {
  const label = canvasTemplateLabelFromNode(node, desc);
  const content = runtimeCodeFromRfNode(node);
  const base = descriptorToTemplateDraft(desc, content, kindIdOverride, label);
  const config = readCanvasTemplateConfig(node);
  const configured = applyCanvasTemplateConfigToTemplateDraft(base, config, label);
  const copy: TemplateDraft = { ...configured, ...behaviorOfTheCopy(desc, configured, intoItsPackage) };
  // A node with nothing in it, saved over the template it is of, leaves the
  // template's source there: its text may never have come to the node.
  const left = !content && intoItsPackage && copy.editor === desc.editor && copy.engine === engineOf(desc)
    ? ownSourceFile(desc, copy.id)
    : undefined;
  // Any other node with nothing in it is saved with no source: starter code
  // would be a chart's document or a Note's words.
  const sourceCode = content || (runsPython(copy) && !left ? STARTER_CODE : "");
  // #662: the node's widgets travel with its code, so the package's source
  // resolves its references. Set values become the template's defaults. A node
  // that holds none has its template's beside the source it leaves there, and
  // where no starter brings them: a Simple View's Time column until it is set.
  const own = normalizeWidgets(node.data?.widgets);
  const held = own.length === 0 && (left || !packageStarterName(desc)) ? desc.widgets ?? [] : own;
  const widgets = held.map(({ value, ...w }) => (value !== undefined ? { ...w, default: value } : w));
  return {
    ...copy,
    sourceCode,
    sourceFilename: sourceCode ? sourceFilenameFor(desc, copy.id, copy.editor, copy.engine) : left ?? "",
    ...(widgets.length > 0 ? { widgets } : {}),
    // A handler runs the nodes of the package whose backend it is.
    ...(intoItsPackage && desc.backendHandler ? { backendHandler: desc.backendHandler } : {}),
  };
}

function categoryFromPackageTemplate(cat: string): Category {
  return WIZARD_CATEGORIES.has(cat) ? (cat as Category) : "computation";
}

function depsRows(record: Record<string, string>): { id: string; pkg: string; range: string }[] {
  return Object.entries(record).map(([pkg, range]) => ({
    id: factoryUiMakeId(),
    pkg,
    range: range ?? "*",
  }));
}

function seedCodeForPackageTemplatePayload(template: PackageTemplatePayload, getStarters?: StartersLookup): string {
  if (!getStarters) return STARTER_CODE;
  const starters = [...getStarters(template.id as NodeTemplateId, false)];
  const wanted = sourceDisplayName(template.source ?? undefined);
  const hit = wanted ? starters.find((t) => t.name === wanted) : starters[0];
  const body = typeof hit?.code === "string" ? hit.code : "";
  return body.trim().length ? body : STARTER_CODE;
}

function packageTemplatePayloadToTemplateDraft(template: PackageTemplatePayload, getStarters?: StartersLookup): TemplateDraft {
  // Empty for a template that ships no source (a behavior bundle drives it):
  // `toApiPayload` then sends it without one, as it is installed (#432).
  const sourceFilename = template.source?.split("/").pop()?.trim() ?? "";
  const portRows = (ports: PackageTemplatePayload["inputPorts"] | undefined) =>
    (ports ?? []).map((p) => ({
      id: factoryUiMakeId(),
      types: normalizePortTypes(p.types),
      cardinality: String(p.cardinality ?? "1"),
    }));
  const engine: Engine = template.engine === "javascript" ? "javascript" : "python";
  return {
    id: template.templateId,
    label: template.label || template.templateId,
    category: categoryFromPackageTemplate(template.category),
    engine,
    editor: template.editor,
    description: template.description ?? "",
    hasCode: !!template.hasCode,
    hasWidgets: !!template.hasWidgets,
    hasGrammar: !!template.hasGrammar,
    inputPorts: portRows(template.inputPorts),
    outputPorts: portRows(template.outputPorts),
    behavior: template.behavior ?? undefined,
    iconRef: template.iconRef ?? undefined,
    paletteOrder: typeof template.paletteOrder === "number" ? template.paletteOrder : undefined,
    sourceFilename,
    sourceCode: seedCodeForPackageTemplatePayload(template, getStarters),
    // #662: a Save As keeps the widgets the existing template declares.
    ...(normalizeWidgets(template.widgets).length > 0 ? { widgets: normalizeWidgets(template.widgets) } : {}),
    ...(template.loadsDataset ? { loadsDataset: true } : {}),
    ...(template.dataIconRefs ? { dataIconRefs: template.dataIconRefs } : {}),
    ...(template.summary ? { summary: template.summary } : {}),
    ...(template.opensOnControls ? { opensOnControls: true } : {}),
  };
}

/** Factory draft from a ``GET /api/packages`` row: the base Save As adds a node to. */
export function draftFromInstalledPackagePayload(
  pkg: PackagePayload,
  getStarters?: StartersLookup,
): Draft {
  const d = makeDraft();
  d.packageId = pkg.packageId;
  d.major = pkg.major;
  d.version = pkg.version;
  d.name = pkg.name;
  d.publisher = pkg.publisher;
  d.description = pkg.description;
  d.license = pkg.license ?? "MIT";
  d.permissions = [...pkg.permissions];
  d.pythonDeps = depsRows(pkg.dependencies.python ?? {});
  d.jsDeps = depsRows(pkg.dependencies.js ?? {});
  d.packageDeps = depsRows(pkg.dependencies.packages ?? {});
  d.lineage = pkg.lineage
    ? {
        forkedFrom: {
          packageId: pkg.lineage.forkedFrom.packageId,
          major: pkg.lineage.forkedFrom.major,
        },
        root: {
          packageId: pkg.lineage.root.packageId,
          major: pkg.lineage.root.major,
        },
      }
    : null;
  d.templates = pkg.templates.map((k) => packageTemplatePayloadToTemplateDraft(k, getStarters));
  if (typeof pkg.createdAt === "string" && pkg.createdAt.trim()) {
    d.createdAt = pkg.createdAt.trim();
  }
  return d;
}

export const SAVE_AS_NEW_PACK = "__save_as_new__";

/** True when Save As into `package` would overwrite an existing kind with the same label. */
export function saveAsWouldReplaceByLabel(pkg: PackagePayload, nodeLabel: string): boolean {
  const norm = normalizeTemplateLabel(nodeLabel);
  if (!norm) return false;
  return pkg.templates.some((k) => normalizeTemplateLabel(k.label) === norm);
}

/** Where Save As, or New node from a Python function, writes its template. */
export type TemplateSaveTarget =
  | { kind: "new"; packageDisplayName?: string }
  | { kind: "installed"; package: PackagePayload };

/** *template* with a source file none of *others* has: its own name, else one
 *  named for its id. Compared in lower case, as some disks do. A file it only
 *  leaves there keeps its name. */
function withItsOwnSourceFile(template: TemplateDraft, others: readonly TemplateDraft[]): TemplateDraft {
  const taken = new Set(others.map((other) => other.sourceFilename.toLowerCase()));
  let name = template.sourceFilename;
  if (!template.sourceCode || !taken.has(name.toLowerCase())) return template;
  const ending = name.slice(name.lastIndexOf("."));
  name = `${template.id}${ending}`;
  for (let n = 2; taken.has(name.toLowerCase()); n++) name = `${template.id}-${n}${ending}`;
  return { ...template, sourceFilename: name };
}

/**
 * The factory install draft that saves ONE template into *target*: a new
 * package holding just it, or an installed package it joins, where the draft
 * names it (`saved`) so the backend takes it as all of that node. In an
 * installed package a template of the same label is replaced, keeping its id;
 * otherwise the template takes *slugBase*, forked away from an id already
 * taken. *makeTemplate* builds the template for the id it ends up with. Shared
 * by Save as package node and New node from a Python function.
 */
export function buildTemplateInstallDraft(opts: {
  label: string;
  slugBase: string;
  makeTemplate: (templateId: string) => TemplateDraft;
  target: TemplateSaveTarget;
  getStarters?: StartersLookup;
  /** A new package's description, and the package it forks, if any. */
  newPackage: { description: string; lineage?: Draft["lineage"] };
}): Draft {
  const { label, slugBase, makeTemplate } = opts;
  if (opts.target.kind === "new") {
    const leaf = normalizePackageIdLeaf(factoryUiMakeId());
    const draft = makeDraft();
    draft.packageId = `curio.canvas.draft.${leaf}`;
    draft.name = opts.target.packageDisplayName?.trim() || `${label} package`;
    draft.publisher = "Local palette";
    draft.description = opts.newPackage.description;
    draft.templates = [makeTemplate(slugBase)];
    draft.lineage = opts.newPackage.lineage ?? null;
    return draft;
  }

  const draft = draftFromInstalledPackagePayload(opts.target.package, opts.getStarters);

  const labelMatchIdx = draft.templates.findIndex(
    (k) => normalizeTemplateLabel(k.label) === normalizeTemplateLabel(label),
  );
  const kindsMap = new Map(draft.templates.map((k) => [k.id, k]));
  const templateId = labelMatchIdx >= 0
    ? draft.templates[labelMatchIdx]!.id
    : kindsMap.has(slugBase) ? forkTemplateSlugAwayFrom(slugBase, kindsMap) : slugBase;
  const others = draft.templates.filter((_, idx) => idx !== labelMatchIdx);
  const template = withItsOwnSourceFile(makeTemplate(templateId), others);
  if (labelMatchIdx >= 0) draft.templates[labelMatchIdx] = template;
  else draft.templates.push(template);
  draft.saved = templateId;
  return draft;
}

/** What the copy of a node of *desc* whose code is *code* may need of the
 *  packages of the open dataflow's owner, which this account lacks: those
 *  whose modules the node can import, and the models its code loads. The
 *  backend names the ones the code uses among the copy's packages. */
function ownersPackagesFor(desc: NodeDescriptor, code: string): Pick<Draft, "ownersModules" | "ownersModels"> {
  const models: NonNullable<Draft["ownersModels"]> = {};
  for (const id of modelIdsInCode(code)) {
    const held = getOwnersCopies()?.find((pkg) => pkg.kind === "model" && [pkg.packageId, pkg.dirName].includes(id));
    if (!held) continue;
    models[id] = { package: held.dirName, name: held.name };
    if (held.weightsFrom) models[id].weightsFrom = held.weightsFrom;
  }
  return {
    ...(desc.package?.importableModules ? { ownersModules: desc.package.importableModules } : {}),
    ...(Object.keys(models).length > 0 ? { ownersModels: models } : {}),
  };
}

/** Build a factory install draft when saving a single canvas node into a package (Save As). */
export function buildSaveAsInstallDraft(opts: {
  canvasNode: RFNode<any>;
  target: TemplateSaveTarget;
  getStarters?: StartersLookup;
}): Draft | null {
  const nt = getFlowNodeCanonicalType(opts.canvasNode as RFNode);
  if (!nt) return null;
  const desc = tryGetNodeDescriptor(nt as NodeTemplateId);
  if (!desc) return null;

  const label = canvasTemplateLabelFromNode(opts.canvasNode, desc);
  const { target } = opts;
  const src = desc.package;
  const intoItsPackage = target.kind === "installed"
    && target.package.packageId === src?.packageId && target.package.major === src?.major;

  // A node of an installed package makes a new package a fork of it, so the
  // Node Catalog groups the two. A built-in node forks nothing.
  let lineage: Draft["lineage"] = null;
  if (src && src.packageId !== BUILTIN_PACKAGE_ID) {
    const from = { packageId: src.packageId, major: src.major };
    lineage = {
      forkedFrom: from,
      root: src.lineage?.root
        ? { packageId: src.lineage.root.packageId, major: src.lineage.root.major }
        : from,
    };
  }
  const draft = buildTemplateInstallDraft({
    label,
    slugBase: canonicalTemplateSlugForDescriptor(desc),
    makeTemplate: (templateId) => templateDraftFromCanvasNode(opts.canvasNode, desc, templateId, intoItsPackage),
    target,
    getStarters: opts.getStarters,
    newPackage: { description: "Created from canvas Save As.", lineage },
  });
  if (src && !intoItsPackage) draft.savedFrom = `${src.packageId}@${src.major}`;
  return { ...draft, ...ownersPackagesFor(desc, runtimeCodeFromRfNode(opts.canvasNode)) };
}

/**
 * The template draft of a node that calls a Python function, from the
 * template the backend wrote (`packagesApi.functionTemplate`), under the id
 * {@link buildTemplateInstallDraft} gives it.
 */
export function functionTemplateDraft(written: FunctionTemplatePayload, templateId: string): TemplateDraft {
  const t = written.template;
  const ports = (list: { types: string[]; cardinality: string }[]) =>
    list.map((p) => ({ id: factoryUiMakeId(), types: normalizePortTypes(p.types), cardinality: p.cardinality }));
  const widgets = normalizeWidgets(t.widgets);
  return {
    id: templateId,
    label: t.label,
    category: categoryFromPackageTemplate(t.category),
    engine: "python",
    editor: "code",
    description: t.description,
    hasCode: t.hasCode,
    hasWidgets: t.hasWidgets,
    hasGrammar: t.hasGrammar,
    inputPorts: ports(t.inputPorts),
    outputPorts: ports(t.outputPorts),
    behavior: t.behavior,
    iconRef: t.iconRef,
    sourceFilename: `${templateId}.py`,
    sourceCode: written.source.code,
    ...(widgets.length > 0 ? { widgets } : {}),
  };
}

/**
 * The factory install draft that adds the template of a node calling a Python
 * function to *target*. A template outside the function's own package
 * depends on that package, which hands its node the function's module.
 */
export function buildFunctionInstallDraft(opts: {
  written: FunctionTemplatePayload;
  target: TemplateSaveTarget;
  getStarters?: StartersLookup;
}): Draft {
  const { written } = opts;
  const draft = buildTemplateInstallDraft({
    label: written.template.label,
    slugBase: written.template.id,
    makeTemplate: (templateId) => functionTemplateDraft(written, templateId),
    target: opts.target,
    getStarters: opts.getStarters,
    newPackage: { description: "Nodes made from Python functions." },
  });
  const own =
    opts.target.kind === "installed" &&
    `${opts.target.package.packageId}@${opts.target.package.major}` === written.package.dirName;
  if (!own) {
    for (const [pkg, range] of Object.entries(written.dependency)) {
      if (!draft.packageDeps.some((d) => d.pkg === pkg)) {
        draft.packageDeps.push({ id: factoryUiMakeId(), pkg, range });
      }
    }
  }
  return draft;
}
