import { isPackageDir } from './packageKeys';

/**
 * The packages Curio is installing by itself: those a dataflow lists, from the
 * moment it opens until each is in the account or its install has failed
 * (`useEnsureWorkflowDeps`). A node of one says so on its card
 * (`UnresolvedNode`), and the catalog drawer offers no Install of it, which
 * would run beside the one under way.
 */
const batches = new Set<Set<string>>();
const listeners = new Set<() => void>();
let revision = 0;

function changed(): void {
  revision += 1;
  for (const listener of Array.from(listeners)) listener();
}

/**
 * Say that *dirNames* (`<id>@<major>`) are being installed. What it answers
 * ends that: for the one package it is given, or for all that are left.
 */
export function startInstalling(dirNames: readonly string[]): (dirName?: string) => void {
  const batch = new Set(dirNames);
  batches.add(batch);
  changed();
  return (dirName) => {
    if (dirName === undefined) batches.delete(batch);
    else batch.delete(dirName);
    changed();
  };
}

/** Whether the package *packageId* is being installed, at *major* when one is given. */
export function isBeingInstalled(packageId: string, major?: number): boolean {
  for (const batch of batches) {
    for (const dirName of batch) {
      if (isPackageDir(dirName, packageId, major)) return true;
    }
  }
  return false;
}

/** One more each time a package starts or ends being installed. */
export function installingRevision(): number {
  return revision;
}

export function subscribeToInstalling(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
