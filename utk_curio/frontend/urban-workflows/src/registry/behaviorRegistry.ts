/**
 * BehaviorRegistry: pluggable interface for node behavior hooks.
 *
 * Manifests can't carry JS code, so each kind references a behavior by
 * string key (e.g. `"code"`, `"vega"`). Built-in behaviors are
 * registered at app startup via `builtinBehaviors.ts`; third-party packages
 * pick from the same set when authoring their manifest's `behavior` field.
 *
 * Beside its hook, a behavior registers the ways its tab does what an agent
 * asks of a view its node draws (`BehaviorWays`), for a node whose template
 * declares a view: how it draws a picture of the view (`picture`,
 * utils/viewPictures), for view.picture, and how it puts an agent's
 * selection back in the view (`select`, utils/references/agentSelections),
 * for view.select. The built-in behaviors register theirs as a package's
 * `behaviors.js` does, through `window.curio.registerBehavior`
 * (registry/index.ts).
 */

import type { BehaviorSelection } from '../utils/references/agentSelections';
import type { BehaviorPicture } from '../utils/viewPictures';
import type { NodeBehaviorHook } from './types';

/** What a behavior registers beside its hook for the views its nodes draw. */
export interface BehaviorWays {
  /** How this tab draws a picture of a view of a node of the behavior. A
   * behavior that registers none draws no picture (`no-picture`). */
  picture?: BehaviorPicture;
  /** How this tab puts an agent's selection back in a view of a node of the
   * behavior, as the badge's Show asks. A behavior that registers none puts
   * none back, and its badge offers no Show. */
  select?: BehaviorSelection;
}

const behaviorRegistry = new Map<string, NodeBehaviorHook>();
const registeredWays = new Map<string, BehaviorWays>();

export function registerBehavior(name: string, hook: NodeBehaviorHook, ways: BehaviorWays = {}): void {
  if (behaviorRegistry.has(name)) {
    console.warn(`Behavior "${name}" already registered; overwriting.`);
  }
  behaviorRegistry.set(name, hook);
  registeredWays.set(name, ways);
}

export function getBehavior(name: string): NodeBehaviorHook | undefined {
  return behaviorRegistry.get(name);
}

/** The hooks Curio's own bundle registered, by name. */
let curiosHooks: ReadonlyMap<string, NodeBehaviorHook> = new Map();

/** Takes what is registered by now as Curio's own: `builtinBehaviors.ts` ends
 * with this, before any package's bundle registers. */
export function sealCuriosBehaviors(): void {
  curiosHooks = new Map(behaviorRegistry);
}

/**
 * Whether *name* is a behavior Curio ships, which every page has whatever
 * packages its account holds. A package's own is not, nor is one of Curio's
 * names its bundle registered a hook of its own under.
 */
export function isCuriosBehavior(name: string | null | undefined): boolean {
  const own = name ? curiosHooks.get(name) : undefined;
  return own !== undefined && own === behaviorRegistry.get(name as string);
}

/** How the behavior *name* draws a picture of a view in this tab, or null
 * when it registers none, or none is named. */
export function behaviorPicture(name: string | null | undefined): BehaviorPicture | null {
  return (name ? registeredWays.get(name)?.picture : undefined) ?? null;
}

/** How the behavior *name* puts an agent's selection back in a view in this
 * tab, or null when it registers none, or none is named. */
export function behaviorSelection(name: string | null | undefined): BehaviorSelection | null {
  return (name ? registeredWays.get(name)?.select : undefined) ?? null;
}
