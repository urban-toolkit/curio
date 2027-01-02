/**
 * A package on the wire: templates, ports, lineage, dependencies, the payload and its metadata PATCH body.
 *
 * The packages service layer (memo dev/143, F1) — the twin of `services/datasetCatalog`
 * and `services/agents`. Components render; this layer owns transport, the hooks over it
 * (F2–F3) and pure logic.
 */
import type { TemplateView } from "../../../registry/types";

export interface PortPayload {
  types: string[];
  cardinality?: string;
}

export interface PackageTemplatePayload {
  id: string; // canonical "<packageId>/<templateId>@<major>"
  templateId: string;
  label: string;
  category: string;
  engine: "python" | "javascript";
  description: string;
  icon: string | null;
  /** "<source>:<icon-id>" key resolved through iconRegistry. */
  iconRef: string | null;
  /** String key into the behaviorRegistry. */
  behavior: string | null;
  /** Sort order in the palette; null means built-in default ordering. */
  paletteOrder: number | null;
  editor: "code" | "widgets" | "grammar" | "none";
  hasCode: boolean;
  hasWidgets: boolean;
  hasGrammar: boolean;
  /** Grammar adapter key (e.g. "vega-lite") when editor === "grammar". */
  grammarId: string | null;
  /** Palette card badge label (e.g. "VEGA", "AUTK"). */
  badge: string | null;
  inputPorts: PortPayload[];
  outputPorts: PortPayload[];
  /** Package-relative path to the optional starter source file. */
  source: string | null;
  /** #662: the widgets a freshly dropped node starts with (metadata.widgets shape). */
  widgets?: unknown[] | null;
  /** Adds a third `'in/out'` handle on top of the standard in/out pair (interaction-loop templates). */
  bidirectional: boolean;
  /** Overrides for the canvas container layout (size, no-content, play-button gate). */
  containerStyle: {
    nodeWidth?: number;
    nodeHeight?: number;
    noContent?: boolean;
    disablePlay?: boolean;
  } | null;
  /** When false, suppresses the provenance editor tab; null = client default (true). */
  hasProvenance: boolean | null;
  /** dev/91: declared backend handler this template's Run invokes through
   * the package backend sandbox (null/absent = ordinary execution). */
  backendHandler?: string | null;
  /** Whether a node of this template loads the dataset it names. */
  loadsDataset?: boolean;
  /** The icon of each type of data such a node can load, or null. */
  dataIconRefs?: Record<string, string> | null;
  /** What a node of this template does, in a few words, or null. */
  summary?: string | null;
  /** Whether a node of this template shows only its controls on its Widgets
   *  tab, and opens there. */
  opensOnControls?: boolean;
  /** Whether the starter is a node's whole content. */
  starterIsContent?: boolean;
  /** The view a node of this template draws for the agents, or null. */
  view?: TemplateView | null;
}


/** Package-relative coordinate (`packageId` + compatibility major). */
export interface PackageLineageCoordPayload {
  packageId: string;
  major: number;
}

/** Fork provenance from manifest `lineage`; surfaced by `/api/packages`. */
export interface PackageLineagePayload {
  forkedFrom: PackageLineageCoordPayload;
  root: PackageLineageCoordPayload;
}

export interface PackageDependencies {
  packages: Record<string, string>;
  python: Record<string, string>;
  js: Record<string, string>;
}

/** A tool a package defines for Curio's agents, as people read it. */
export interface PackageToolPayload {
  /** Its id in the package: an agent calls it as `<packageId>/<id>`. */
  id: string;
  label: string;
  description: string;
  /** `change` for one that also gives back a change of the dataflow. */
  effect: "read" | "change";
}

/** A skill a package ships for Curio's agents. */
export interface PackageSkillPayload {
  name: string;
  /** When an agent uses the skill, in the skill's own words. */
  description: string;
}

/** A package a node needs: its `<packageId>@<major>` and its name. */
export interface NeededPackage {
  package: string;
  name: string;
}

/** `model` for a model package, which ships its weights under `models/` and
 *  shows in the Model Catalog; `node` for every other package, which shows in
 *  the Node Catalog. */
export type PackageKind = "node" | "model";

/** Weights a model package ships without, which Curio downloads the first
 *  time a node runs the model, each file checked against its digest: files
 *  of a Hugging Face repository at one commit, or files each at a URL of its
 *  own, with its size. */
export type ModelFetchPayload =
  | {
      huggingface: string;
      revision: string;
      files: Array<{ path: string; sha256?: string; gitSha1?: string }>;
    }
  | {
      files: Array<{ path: string; url: string; size: number; sha256: string }>;
    };

/** How a model package's weights run: its manifest's `model` block. */
export interface ModelBlockPayload {
  /** What the model does, any lowercase name its manifest gives, such as
   *  `semantic-segmentation`: a model swaps a node's only of its own type. */
  type: string;
  /** `torch`: PyTorch weights the package's own code loads, which its
   *  `fetch` names. */
  runtime: "onnx" | "transformers" | "torch";
  /** The weights under `models/`. */
  entry: string;
  labels: string[];
  sizeBytes: number;
  /** The weights' license; the package's `license` is its code's. */
  license: string;
  publisher: string;
  input?: {
    width: number;
    height: number;
    dtype: "uint8" | "float32";
    layout: "NCHW" | "NHWC";
    scale: number;
    mean?: number[];
    std?: number[];
  };
  licenseFile?: string;
  homepage?: string;
  discoverySource?: Record<string, unknown>;
  fetch?: ModelFetchPayload;
  /** Listings only: the weights are not on this Curio yet (a pip install
   *  left them out, or `fetch` names them), so a node's first run downloads
   *  them. */
  downloadsOnFirstUse?: boolean;
}

export interface PackagePayload {
  packageId: string;
  major: number;
  version: string;
  name: string;
  publisher: string;
  description: string;
  license: string | null;
  permissions: string[];
  dependencies: PackageDependencies;
  templates: PackageTemplatePayload[];
  dirName: string;
  /** Fork provenance when declared in manifest; otherwise null from API. */
  lineage: PackageLineagePayload | null;
  /** Canonical catalog family key (`lineage.root` coordinate or `dirName`). */
  familyKey: string;
  /** Normalised from manifest `distribution.channel` (default stable). */
  channel: string;
  /** Catalog endpoint only — true when the user already has this coord installed. */
  installed?: boolean;
  /**
   * ISO 8601 instant from manifest ``createdAt``. Omitted only for malformed legacy rows.
   */
  createdAt?: string;
  /**
   * Epoch milliseconds for ``manifest.createdAt`` (canonical package creation / authoring time).
   * Zero when absent; API lists sort newest-first primarily by this field.
   */
  createdAtMs?: number;
  /**
   * Epoch ms of ``manifest.json`` filesystem mtime (diagnostic — not used for canonical ordering).
   */
  installUpdatedAtMs?: number;
  /**
   * README body, capped to 64 KiB by the backend. Surfaced by ``_manifest_to_payload``
   * for installed packages only (catalog rows omit it). Used by ``PackageMetadataModal``
   * to pre-populate the README field.
   */
  readme?: string;
  /** When the manifest's package is read-only (e.g. ``curio.builtin@1``). */
  readOnly?: boolean;
  /** The package's own interface bundle (``scripts/behaviors.js``), when it ships one. */
  behaviorScript?: string;
  /** `model` for a model package, which ships its weights under `models/`; else `node`. */
  kind?: PackageKind;
  /** A model package's `model` block. */
  model?: ModelBlockPayload;
  /** Listings only: the Python modules the package ships under `sources/`,
   *  which its nodes import (`deep_umbra`). */
  modules?: string[];
  /** The tools it defines for Curio's agents, in its manifest's order. */
  tools?: PackageToolPayload[];
  /** Listings only: the skills it ships for Curio's agents, by name. */
  skills?: PackageSkillPayload[];
  /** The listing of another account's dataflow only: every module a node of
   *  the package can import, by name, with the package that ships it. */
  importableModules?: Record<string, NeededPackage>;
  /** That listing only: whether the shared catalog has the package at its major. */
  inCatalog?: boolean;
  /** That listing only, on a model whose weights Curio downloads: where they
   *  come from, as the refusal of a saved node that loads it says it. */
  weightsFrom?: string;
  /** The store listing asked with `usage` only: whether one of the account's
   *  dataflows uses the package (its lockfile names it), or another package of
   *  the account needs it. A catalog page offers Remove from account only when
   *  this is `false`. */
  inUse?: boolean;
  /**
   * Catalog endpoint only - whether THIS user published it, and may therefore
   * withdraw it. The peer of `AgentCard.publishable`.
   *
   * The UI used to gate Unpublish on `readOnly !== true`, which is not the same
   * question: `readOnly` is an author's opt-in that almost no manifest sets, so
   * the gate matched nearly every package and offered Unpublish on ones that
   * shipped with the deployment. Computed by the backend from the publisher
   * record, and enforced there too - the unpublish route now 403s a
   * non-publisher rather than trusting this flag.
   */
  publishable?: boolean;
}

/** Partial-update body for `PATCH /api/packages/<dirName>` (metadata editor). */
export interface PackageMetadataUpdate {
  name?: string;
  description?: string;
  publisher?: string;
  license?: string | null;
  permissions?: string[];
  readme?: string;
  compatibility?: { curioRuntime?: string };
}
