/**
 * What a node's template is called, on any page. A dataset's details name the
 * nodes that use it, and a scenario's its own, over pages that draw no node and
 * so hold no node registry (`registryFiller.ts`): there the labels come from
 * the listing the registry is filled from, `GET /api/packages`.
 */
import { packagesApi } from '../services/packages/packagesApi';
import { tryGetNodeDescriptor } from './nodeRegistry';
import { splitCanonicalNodeType } from './packageKeys';

/** By type: a template's versioned id, and its unversioned one, which names the
 *  latest installed major, as in the registry. */
let labels: ReadonlyMap<string, string> = new Map();

/** The last read asked for: an earlier one that answers after it says nothing. */
let lastRead = 0;

/** Read them again. Never rejects: a read that fails leaves what is known. */
export async function readTemplateLabels(): Promise<void> {
  lastRead += 1;
  const read = lastRead;
  try {
    const { packages } = await packagesApi.listInstalled();
    if (read !== lastRead) return;
    const found = new Map<string, string>();
    for (const pkg of [...(packages ?? [])].sort((a, b) => a.major - b.major)) {
      for (const { id, label } of pkg.templates ?? []) {
        found.set(id, label);
        const unversioned = splitCanonicalNodeType(id)?.unversioned;
        if (unversioned) found.set(unversioned, label);
      }
    }
    labels = found;
  } catch (error) {
    if ((error as { status?: number }).status !== 401) {
      console.warn('Failed to read what the installed packages call their nodes:', error);
    }
  }
}

/** The registry holds every installed package from now on, and answers for them all. */
export function forgetTemplateLabels(): void {
  lastRead += 1;
  labels = new Map();
}

/** The label of the template of a node of *nodeType*, or undefined for one that
 *  no installed package has, as far as the page knows. */
export function templateLabel(nodeType: string): string | undefined {
  return tryGetNodeDescriptor(nodeType)?.label ?? labels.get(nodeType);
}
