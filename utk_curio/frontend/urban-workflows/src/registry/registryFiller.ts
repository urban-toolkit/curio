/**
 * What fills the node registry from the installed packages, on a page that
 * holds the registry. `packagesClient.ts` puts it here as it loads, which it
 * does with the canvas and the dashboard alone (`nodeSystem.ts`): a node's
 * descriptor holds the behavior that draws it, and with it every kind of node.
 * On any other page it stays null, and a refresh reads what the templates are
 * called (`packageRegistryBootstrap.ts`).
 */
import type { NodeDescriptor } from './types';

export const registryFiller: { fill: (() => Promise<NodeDescriptor[]>) | null } = { fill: null };
