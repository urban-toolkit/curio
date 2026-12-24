import { useCallback } from "react";
import { useToastContext } from "../ToastProvider";
import {
  dependencyFailureNotice,
  notifyPackageCatalogRefresh,
  packagesApi,
  signedInSession,
  type WorkflowDepImportFailure,
} from "../../services/packages";
import { startInstalling } from "../../registry/installingPackages";
import { refreshPackageRegistry } from "../../registry/packageRegistryBootstrap";

interface DataflowSpec {
  // Index signature avoids TS "weak type" assignability errors when callers
  // pass a spec narrowed to a different dataflow shape (e.g. {nodes, edges}).
  dataflow?: { packages?: unknown } & Record<string, unknown>;
}

/**
 * Returns a fire-and-forget `ensureWorkflowDeps(spec)` that installs the
 * catalog packages a dataflow declares it depends on (`dataflow.packages`)
 * but the user hasn't installed yet. Installing a package
 * provisions both its nodes and its declared python libraries — a dataflow
 * depends on packages, and the libraries follow. Non-blocking: the canvas stays usable
 * while pip runs; nodes executed before it finishes fail with a normal
 * ModuleNotFoundError and succeed on re-run.
 *
 * Each package is asked for on its own, so one that cannot be installed keeps
 * no other out, and what the page shows of a package follows as soon as it is
 * in or has failed: its nodes, whose cards say meanwhile that it is being
 * installed (`registry/installingPackages`), and an open catalog drawer. Those
 * the check does not name, in the account already or in neither the account
 * nor the catalog, stop saying so as soon as it answers.
 *
 * Call this whenever a dataflow is loaded through a deliberate user action
 * (opening your own project, importing a workflow file, generating one from
 * an LLM goal). Do NOT call it for passively-opened foreign content — most
 * notably a read-only shared link the visitor can't execute nodes on — even
 * though package installs are catalog-scoped (no arbitrary pip names),
 * pulling a package into the visitor's store on a drive-by is still wrong.
 */
export function useEnsureWorkflowDeps() {
  const { showToast } = useToastContext();

  return useCallback(
    (spec: DataflowSpec) => {
      const declared = spec?.dataflow?.packages;
      const packages = Array.isArray(declared)
        ? (declared as unknown[]).filter((p): p is string => typeof p === "string")
        : [];
      if (packages.length === 0) return;

      // Before the check answers, so a node of a package on its way never says
      // first that it is missing.
      const doneInstalling = startInstalling(packages);
      const sameSession = signedInSession();
      void (async () => {
        // The check is best-effort: a failure here (older backend without the
        // route, a transient dev-reloader restart) stays silent and never
        // asserts an install failure for packages that may already be ready.
        let needed: string[];
        let broken: WorkflowDepImportFailure[];
        try {
          const probe = await packagesApi.checkWorkflowDeps(packages);
          needed = probe.packages;
          broken = probe.broken ?? [];
        } catch (err) {
          console.error("Workflow dependency check failed:", err);
          return;
        }
        // Nothing is installed for the others, however long these take.
        for (const dirName of packages) {
          if (!needed.includes(dirName)) doneInstalling(dirName);
        }

        // Installed, version-satisfying, and still not importable — a wheel
        // whose native extension won't load. Say so instead of installing:
        // pip would report "already satisfied" and change nothing, and the
        // user would otherwise meet this as a raw ImportError from whichever
        // node happened to run first.
        if (broken.length) {
          const detail = broken
            .map((b) => `${b.dep} (${b.error})`)
            .join("; ");
          showToast(
            `This dataflow needs ${detail}. The library is installed but cannot be ` +
              `imported, so reinstalling will not help — repair it in the Curio ` +
              `environment before running these nodes.`,
            "error",
          );
        }

        if (!needed.length) return;
        showToast(
          `This dataflow depends on packages that aren't installed: ${needed.join(", ")}. Installing them now…`,
          "warning"
        );
        const installed: string[] = [];
        const failed: string[] = [];
        let takeDownFailure: (() => void) | undefined;
        const importErrors: Record<string, string> = {};
        for (const dirName of needed) {
          // The rest would go to the next account signed in.
          if (!sameSession()) return;
          try {
            const result = await packagesApi.installWorkflowDeps([dirName]);
            installed.push(dirName);
            Object.assign(importErrors, result?.importErrors);
          } catch (err) {
            console.error(`Workflow dependency install of ${dirName} failed:`, err);
            failed.push(dirName);
            // Said as it happens, since the packages left can take minutes, in
            // one message that names all that failed so far.
            takeDownFailure?.();
            takeDownFailure = showToast(
              `Could not install ${failed.join(", ")}. Nodes may fail until these are installed manually.`,
              "error"
            );
          }
          // The registry reads the account's packages again: one that is in has
          // its nodes, and one that failed is out of the account again.
          try {
            await refreshPackageRegistry();
          } catch {
            /* palette refresh is best-effort; what the install did stands */
          }
          doneInstalling(dirName);
          notifyPackageCatalogRefresh();
        }

        if (installed.length) {
          // The package arrived, but one of its libraries cannot be imported -
          // pip counts metadata as satisfaction, so this reads as a clean
          // install right up until a node touches the library. Saying
          // "Installed" here would be the last chance to tell them, missed.
          // Drop what the /check toast above already named: that toast fired
          // for exactly the libraries that were installed-but-unimportable, and
          // the install cannot have repaired them (pip counts them satisfied
          // and skips). Repeating them stacks two persistent red toasts about
          // one library.
          const alreadyReported = new Set(broken.map((b) => b.dep));
          const unreported = Object.fromEntries(
            Object.entries(importErrors).filter(([lib]) => !alreadyReported.has(lib)),
          );
          const names = installed.join(", ");
          const notice = dependencyFailureNotice(`Installed ${names}`, { importErrors: unreported });
          if (notice) {
            showToast(notice, "error");
          } else {
            showToast(`Installed ${names}.`, "success");
          }
        }
      })().finally(() => doneInstalling());
    },
    [showToast]
  );
}
