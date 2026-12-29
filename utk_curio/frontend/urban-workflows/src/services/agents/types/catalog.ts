/**
 * Catalog-scope shapes: definition cards, requirements, install results, facets, and the deployment provider default.
 *
 * Split out of `api/agentsApi.ts` (memo dev/142, F1); every shape keeps its name.
 */

/** One agent card as returned by the backend (camelCase). */
export interface AgentCard {
  id: string; // e.g. "agent.acme.my-helper"
  version: string;
  dirName: string; // "<id>@<major>"
  name: string;
  category: string; // data | node | canvas | view | package | evaluate
  purpose: string;
  capabilities: string[];
  hooks: string[]; // compatible target kinds: node | canvas | connection
  provenance: { publisher: string; trust: string | null };
  imported: boolean;
  installedInProject: boolean;
  published: boolean;
  /** Eligible for Publish: an owned, store-backed definition (not a built-in). */
  publishable: boolean;
  /** Which list this card came from. Same vocabulary as the drawer's tabs
   *  (AgentScope) - one set of words for one idea. */
  scope: "browse" | "imports" | "installed";
  /** dev/106: server-resolved hard dependencies (``requiresAgents``) — what an
   * Install adds alongside this agent. ``[]`` for every leaf agent. */
  requiresAgents: AgentRequirement[];
  /** Whether the agent is a catalog card. Every listing shows cards only; an
   * internal built-in runs as a delegate and is never listed or attached. */
  inCatalog?: boolean;
  /** The tools it uses in a chat, what it reads before what it changes and what it proposes to install. */
  tools?: AgentTool[];
  /** Which tools of the packages its dataflow uses its chat holds beside them:
   *  all of them, or those that read; null for an agent with no chat. */
  packageTools?: "all" | "reads" | null;
  /** What another agent, Solve or the agent itself can ask it to do. */
  modes?: AgentMode[];
  /** When each of its prompt files runs, in the order to show them. */
  promptRuns?: AgentPromptRuns[];
}

/** One tool an agent uses in a chat, by its plain-word label. */
export interface AgentTool {
  id: string;
  label: string;
  /** The package that defines it, for a package's tool the agent's manifest names. */
  package?: { dirName: string; name: string };
}

/** One mode of an agent: the capabilities it covers, the prompt file it runs,
 *  and who asks for it (agents by name, and "Solve"). */
export interface AgentMode {
  label: string;
  capabilities: string[];
  prompt: string | null;
  askedBy: string[];
}

/** When one prompt file runs: "every call", "a message you type", or the
 *  label of each mode that runs it. */
export interface AgentPromptRuns {
  path: string;
  runs: string[];
}

/** An agent, and optionally one of its capabilities, that reads a catalog
 * setting. A null capability means every run of the agent. */
export interface CatalogSettingReader {
  agentId: string;
  agentName: string;
  capability: string | null;
  /** An internal agent: it runs only as a delegate, never as a card. */
  internal: boolean;
}

/** One catalog setting: a value the user owns, such as the keyword types. */
export interface CatalogSetting {
  key: string;
  label: string;
  description: string;
  /** JSON Schema of the value. */
  schema: Record<string, unknown>;
  default: unknown;
  value: unknown;
  isDefault: boolean;
  readBy: CatalogSettingReader[];
}

export interface CatalogSettingsResponse {
  settings: CatalogSetting[];
  /** False for an account that may not change them, with the reason. */
  editable: boolean;
  reason: string | null;
}

/** One direct hard dependency of an agent (dev/106). */
export interface AgentRequirement {
  id: string;
  name: string;
  /** The visible coordinate an install would add; null when visible nowhere. */
  coord: string | null;
  visible: boolean;
  installedInProject: boolean;
}

/** dev/106: the install response — the lockfile plus what this call added. */
export interface AgentInstallResponse {
  agents: string[];
  /** Coords newly added by this call, root first (empty on an idempotent re-install). */
  installed: string[];
  /** The root's required closure (installed or not). */
  required: string[];
}

/** Facet counts, keyed by facet then by value. Every key is present at zero,
 *  so a rail renders a complete set of rows rather than only the populated
 *  ones - the same contract `GET /api/datasets/catalog` returns. */
export interface AgentCatalogFacets {
  category: Record<string, number>;
  origin: Record<string, number>;
}

export interface AgentListResponse {
  /** The rows. `agents` is the historical name and still returned; `items`
   *  matches the other catalogs and is what new surfaces should read. */
  agents: AgentCard[];
  items?: AgentCard[];
  /** Present on `/catalog` only; the scoped lists have nothing to facet. */
  facets?: AgentCatalogFacets;
}
