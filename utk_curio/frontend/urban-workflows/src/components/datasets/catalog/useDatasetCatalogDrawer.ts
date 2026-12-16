import {
  useCallback,
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
  useState,
  useTransition,
  type DragEvent,
} from "react";
import { useFlowContext } from "../../../providers/FlowProvider";
import { useAgentsDataflowId } from "../../../providers/agents/useAgentsDataflowId";
import { hostedGuestSignInNote, useHostedGuest } from "../../apiSettings/useHostedGuest";
import { useDatasetDetails, viewDatasetDetailsToast } from "./datasetDetailsContext";
import { useToastContext } from "../../../providers/ToastProvider";
import {
  beginDatasetDrag,
  canvasLoadsDatasetInCodeOnly,
  endDatasetDrag,
  writeDatasetDragData,
  DatasetCatalogItem,
  DatasetSortMode,
  DATASET_CATALOG_REFRESH_EVENT,
  datasetCatalogApi,
  datasetDisplayTitle,
  isLayerGroupId,
  isInThisDataflow,
  notifyDatasetCatalogRefresh,
  useDatasetImport,
  useDatasetCatalog,
} from "../../../services/datasetCatalog";
import { buildSaveableLiveOutputs } from "../../../utils/saveOutputDataset";
import { resolveComputedInstallTitle } from "../../../utils/palettePackageFactoryDraft";
import { addDatasetToDataflow } from "./dataflowDatasetRef";
import { datasetIdsOf, usageOf } from "./cardDatasets";
import { useAskTheOwner } from "../useAskTheOwner";
import { permanentDeletionNotice } from "../../../services/retentionCopy";
import { codeOnlyDataflows, codeOnlyWarning } from "../../../services/codeOnlyUsage";
import type { DrawerTab } from "./datasetCatalogDrawerTypes";
import { tabOrigin } from "./datasetCatalogDrawerTypes";

/** A pending confirmation (#196, #197). The hook cannot render, so it holds the
 *  question and the drawer component paints it with `ConfirmDialog`. */
export interface DatasetConfirmAction {
  title: string;
  body: string;
  confirmLabel: string;
  destructive: boolean;
  /** Returns the action's promise so callers (and tests) can await it. */
  run: () => Promise<void>;
}

export function useDatasetCatalogDrawer(presented: boolean) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const { projectId, projectName, ensureProjectId, setDataflowDatasets, outputs, nodes, defaultSaveOutputDataset, pendingInstalls, beginPendingInstall, endPendingInstall } = useFlowContext();
  // The dataflow the drawer lists, by the rule the canvas's agents and runs
  // follow: the one the owner's canvas saves, the one an invited editor's
  // route opened, none on a watcher's canvas.
  const dataflowId = useAgentsDataflowId();
  // On the owner's dataflow, an invited editor's Add to project asks her
  // (`useAskTheOwner`), and his Remove from project changes her dataflow
  // alone, as his deleting a node does.
  const askTheOwner = useAskTheOwner();
  const hostedGuest = useHostedGuest();
  // The canvas's one dataset details modal, the same one the palettes and the
  // Dataset Finder open (`CanvasDatasetDetailsProvider`), and the one this
  // drawer's toasts offer.
  const { openDatasetDetails: openDetails } = useDatasetDetails();
  const { showToast } = useToastContext();
  const [tab, setTab] = useState<DrawerTab>("browse");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [sort, setSort] = useState<DatasetSortMode>("recent");
  const [pinned, setPinned] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [publishingId, setPublishingId] = useState<string | null>(null);
  const [confirmAction, setConfirmAction] = useState<DatasetConfirmAction | null>(null);
  const [, startUiTransition] = useTransition();

  const liveOutputs = useMemo(() => {
    if (!presented) return undefined;
    return buildSaveableLiveOutputs(outputs, nodes, defaultSaveOutputDataset);
  }, [presented, outputs, nodes, defaultSaveOutputDataset]);

  useEffect(() => {
    const handle = window.setTimeout(() => setDebouncedSearch(search), 280);
    return () => window.clearTimeout(handle);
  }, [search]);

  const catalog = useDatasetCatalog({
    dataflowId,
    search: debouncedSearch,
    sort,
    origin: tabOrigin(tab),
    includeHub: true,
    // Fold an OSM import's per-layer datasets into one bundle-shaped group card
    // + tabbed detail. The palette (separate hook) keeps individual layers.
    groupOsm: true,
    liveOutputs,
    enabled: presented,
  });

  const catalogItems = useDeferredValue(catalog.items);

  useEffect(() => {
    if (!presented) return;
    // No per-key bustCache: notifyDatasetCatalogRefresh invalidates the whole
    // cache before it dispatches, so every key is already gone by the time
    // this listener runs. The old argument busted one key and left the
    // palette's differently-keyed entry stale.
    const onRefresh = () => void catalog.reload();
    window.addEventListener(DATASET_CATALOG_REFRESH_EVENT, onRefresh);
    return () => window.removeEventListener(DATASET_CATALOG_REFRESH_EVENT, onRefresh);
  }, [catalog.reload, presented]);
  // Computed node outputs are account-level Data Catalog assets: once generated
  // they are saved to the user's store (a real ``dirName``) and shown here as
  // available — not installed — items so they can be installed into a project
  // later. Only a genuinely *ephemeral* live output — a session-only row folded
  // in from ``liveOutputs`` that has NOT been persisted (no store folder) — is
  // transient noise and dropped. Persisted computed datasets (with a
  // ``dirName``), installed datasets, and hub/imported datasets are all kept.
  const visibleItems = useMemo(
    () =>
      catalogItems.filter(
        (item) =>
          !(item.origin === "computed" && item.installed !== true && !item.dirName),
      ),
    [catalogItems],
  );

  const items = useMemo(() => {
    const needle = debouncedSearch.trim().toLowerCase();
    const matchesSearch = (item: DatasetCatalogItem) => {
      if (!needle) return true;
      const haystack = [
        item.title,
        item.description,
        item.sourceLabel,
        item.format,
        ...(item.tags ?? []),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(needle);
    };

    let list = visibleItems;
    if (tab === "installed") {
      // Only genuinely-installed datasets — matches the palette's
      // isUserInstalledDataset (installed === true). The old `origin !== "hub"`
      // proxy also showed never-installed and just-uninstalled computed/imported
      // rows, so an uninstalled dataset lingered here until a page refresh
      // flipped its origin back to "hub".
      // `isInThisDataflow`, not a bare `installed === true`: a dataflow is
      // created on its first save, so before that nothing is installed and this
      // tab rendered empty even for datasets the user had just added to every
      // project. Those ARE in this dataflow, one save away.
      list = list.filter((item) => isInThisDataflow(item, Boolean(dataflowId)));
    } else if (tab === "computed") {
      list = list.filter((item) => item.origin === "computed" || Boolean(item.producerNodeId));
    }
    return list.filter(matchesSearch);
  }, [catalogItems, tab, debouncedSearch, dataflowId]);

  const installedCount = useMemo(
    () => catalogItems.filter((item) => isInThisDataflow(item, Boolean(dataflowId))).length,
    [catalogItems, dataflowId],
  );

  const computedCount = useMemo(
    () =>
      visibleItems.filter((item) => item.origin === "computed" || Boolean(item.producerNodeId))
        .length,
    [visibleItems],
  );

  const tabInstalledCount =
    catalogItems.length > 0
      ? installedCount
      : (catalog.facets.origin.imported ?? 0) +
        (catalog.facets.origin.computed ?? 0) +
        (catalog.facets.origin.source_node ?? 0);

  const tabComputedCount =
    catalogItems.length > 0 ? computedCount : (catalog.facets.origin.computed ?? 0);

  // The dataflow an action writes to, made first if it never was saved: an
  // account's, and a hosted guest's own, kept until the server starts again.
  const dataflowIdFor = useCallback((): Promise<string | null> => ensureProjectId(), [ensureProjectId]);

  const performInstall = useCallback(
    async (dataset: DatasetCatalogItem) => {
      if (askTheOwner) {
        setBusyId(dataset.id);
        try {
          await askTheOwner(dataset, { add: true });
        } finally {
          setBusyId(null);
        }
        return;
      }
      const id = await dataflowIdFor();
      if (!id) return;
      setBusyId(dataset.id);
      beginPendingInstall({
        key: dataset.id,
        datasetId: dataset.id,
        label: dataset.title,
        producerNodeId: dataset.producerNodeId ?? undefined,
        format: dataset.format,
      });
      try {
        const isGroup = isLayerGroupId(dataset.id);
        const installedItems = await addDatasetToDataflow(
          id,
          dataset,
          setDataflowDatasets,
          resolveComputedInstallTitle(dataset),
        );
        showToast(
          isGroup
            ? `Added ${installedItems.length} layers from ${dataset.title} to this project.`
            : `Added ${dataset.title} to this project.`,
          "success",
          viewDatasetDetailsToast(openDetails, dataset.id, { fallbackDataset: dataset }),
        );
      } catch (err) {
        showToast((err as Error)?.message || "Could not add dataset.", "error");
      } finally {
        endPendingInstall(dataset.id);
        setBusyId(null);
      }
    },
    [askTheOwner, dataflowIdFor, setDataflowDatasets, showToast, beginPendingInstall, endPendingInstall, openDetails],
  );

  // #196: the Data catalog confirms an add too, so all three catalogs agree.
  // The Node catalog's richer InstallPermissionsDialog stays as it is — it has
  // permissions and dependency conflicts to disclose that a dataset does not.
  const onInstall = useCallback(
    (dataset: DatasetCatalogItem) => {
      const title = datasetDisplayTitle(dataset);
      const isGroup = isLayerGroupId(dataset.id);
      const layerCount = isGroup ? (dataset.groupLayerIds ?? []).length : 0;
      setConfirmAction(
        askTheOwner
          ? {
              title: `Ask to add ${title}?`,
              body: `Ask the dataflow's owner to add ${title} to this dataflow? It is added once the owner applies your request.`,
              confirmLabel: "Ask the owner",
              destructive: false,
              run: () => performInstall(dataset),
            }
          : {
              title: `Add ${title}?`,
              body: isGroup
                ? `Add all ${layerCount} layers from ${title} to this project?`
                : `Add ${title} to this project?`,
              confirmLabel: "Add to project",
              destructive: false,
              run: () => performInstall(dataset),
            },
      );
    },
    [askTheOwner, performInstall],
  );

  const performUninstall = useCallback(
    async (dataset: DatasetCatalogItem) => {
      // An editor's tab saves no dataflow: it removes from the one it opened.
      const id = askTheOwner ? dataflowId : await dataflowIdFor();
      if (!id) return;
      setBusyId(dataset.id);
      try {
        const isGroup = isLayerGroupId(dataset.id);
        const memberIds = datasetIdsOf(dataset);
        for (const memberId of memberIds) {
          try {
            await datasetCatalogApi.uninstallFromDataflow(id, memberId);
          } catch (err) {
            // A layer that wasn't installed is fine during a group uninstall.
            // A dataset's own Remove says what the server answered, as its
            // Add to project does.
            if (!isGroup) throw err;
          }
        }
        setDataflowDatasets((prev) => {
          const removed = new Set(memberIds.map(String));
          return prev.filter((row) => !removed.has(String(row?.datasetId || row?.id)));
        });
        // Single refresh event; this hook's own listener does the reload (#178).
        notifyDatasetCatalogRefresh();
        const title = datasetDisplayTitle(dataset);
        showToast(
          isGroup
            ? `Removed ${title} (${memberIds.length} layers) from this project.`
            : `Removed ${title} from this project.`,
          "success",
          viewDatasetDetailsToast(openDetails, dataset.id, { fallbackDataset: dataset }),
        );
      } catch (err) {
        // The listing is read again: a Remove the server answers with an
        // error may still have taken the dataset out of this dataflow, as
        // when its updated date could not be written now.
        notifyDatasetCatalogRefresh();
        showToast((err as Error)?.message || "Could not remove dataset.", "error");
      } finally {
        setBusyId(null);
      }
    },
    [askTheOwner, dataflowId, dataflowIdFor, setDataflowDatasets, showToast, openDetails],
  );

  /** The datasets removing this from the dataflow also deletes from the
   *  account, each by its own id (`datasetIdsOf`): a layer group's layers,
   *  each as a single dataset is.
   *
   *  The backend deletes an ``imported.*`` upload's store folder once no other
   *  dataflow references it (``_remove_orphaned_imported_store_dir``).
   *  Computed and source-node datasets are never deleted
   *  this way. Usage is read BEFORE the removal, so the current dataflow is
   *  still counted - one user means this one and nothing else.
   */
  const deletedByRemove = useCallback(
    async (dataset: DatasetCatalogItem): Promise<string[]> => {
      // An editor's removal deletes nothing from any store, and neither does
      // a hosted guest's, which changes their own copy of the dataflow: the
      // upload stays in the store every guest reads.
      if (askTheOwner || hostedGuest) return [];
      if (dataset.origin === "computed" || dataset.origin === "source_node") return [];
      // Each one's store folder: the card's own, or a layer's, which the
      // layer's id names (`<id>@<major>`).
      const uploads = datasetIdsOf(dataset).filter((id) =>
        String(id === dataset.id ? dataset.dirName ?? "" : id).startsWith("imported."),
      );
      const deletes = await Promise.all(
        uploads.map(async (id) => {
          try {
            const usage = await datasetCatalogApi.datasetUsage(id);
            // Only the usages the backend's gate actually counts. It ignores a
            // dataflow that names the dataset in node source alone, so counting
            // those here would promise the file survives while the backend
            // deletes it - the confirmation has to predict what really happens.
            return usage.filter((u) => !u.codeOnly).length <= 1;
          } catch {
            // If usage cannot be resolved the backend keeps the folder, so the
            // honest answer is "no deletion" rather than a warning that may be
            // false. The removal itself is unaffected either way.
            return false;
          }
        }),
      );
      return uploads.filter((_id, at) => deletes[at]);
    },
    [askTheOwner, hostedGuest],
  );

  // #197 gave the other two catalogs a confirmation for this and left the Data
  // drawer performing it on a single click - the one of the three that can
  // permanently delete a file from the account while doing it.
  /** Dataflows whose nodes name this dataset in code but hold no ref to it.
   *
   *  Nothing rewrites node source on removal, so those calls stay behind and
   *  raise a per-id error on the node's next run. That is worth saying BEFORE
   *  the removal, because applying a dataset is what wrote the call in the
   *  first place - so this is the ordinary flow, not a corner case.
   *
   *  This dataflow is read from its canvas, as the Model Catalog's Remove
   *  reads its own (`codeOnlyDataflows`): the ref the removal takes out is
   *  what makes its saved row count the dataset as kept.
   */
  const codeOnlyUsers = useCallback(
    (dataset: DatasetCatalogItem): Promise<string[]> => {
      // Each dataset the card stands for (`datasetIdsOf`): a layer group's
      // layers, each read as a single dataset is, the card's own id their
      // group's, as the catalog folds them into it.
      const ids = datasetIdsOf(dataset);
      const groupOf = (id: string) => (id === dataset.id ? dataset.groupId : dataset.id);
      return codeOnlyDataflows(
        {
          id: projectId,
          name: projectName,
          inCodeOnly: ids.some((id) =>
            canvasLoadsDatasetInCodeOnly(nodes ?? [], { ...dataset, id, groupId: groupOf(id) }, projectId),
          ),
        },
        () => usageOf(ids),
      );
    },
    [nodes, projectId, projectName],
  );

  const onUninstall = useCallback(
    async (dataset: DatasetCatalogItem) => {
      const title = datasetDisplayTitle(dataset);
      const [deleted, codeUsers] = await Promise.all([
        deletedByRemove(dataset),
        codeOnlyUsers(dataset),
      ]);
      // The Model Catalog's Remove says it the same way (`codeOnlyUsage`).
      const codeWarning = codeOnlyWarning(
        codeUsers,
        "dataset",
        (several) => `That code is left as it is and will fail the next time ${several ? "those nodes run" : "it runs"}.`,
      );
      // A layer group whose other layers another dataflow uses names the
      // layers the Remove deletes.
      const someLayers = deleted.length > 0 && deleted.length < datasetIdsOf(dataset).length;
      const names = deleted.map((id) => {
        const layer = dataset.groupLayers?.find((it) => it.id === id);
        return layer?.layerName || layer?.title || id;
      });
      const layerNames =
        names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names.join("");
      setConfirmAction({
        title: `Remove ${title}?`,
        body:
          (askTheOwner
            ? `Remove ${title} from this dataflow?

The dataset stays in the Data Catalog of the dataflow's owner.`
            : someLayers
            ? `Remove ${title} from this project?

No other dataflow uses ${deleted.length === 1 ? `its layer ${layerNames}, so it is` : `its layers ${layerNames}, so they are`} also deleted from your Data Catalog. Its other layers stay in your Data Catalog and in any other dataflow using them.`
            : deleted.length > 0
            ? `Remove ${title} from this project?

No other dataflow uses it, so the uploaded file is also deleted from your Data Catalog.`
            : `Remove ${title} from this project?

The dataset stays in your Data Catalog and in any other dataflow using it.`) +
          codeWarning,
        confirmLabel: deleted.length > 0 ? "Remove and delete" : "Remove",
        destructive: true,
        run: () => performUninstall(dataset),
      });
    },
    [askTheOwner, codeOnlyUsers, deletedByRemove, performUninstall],
  );

  const onPublish = useCallback(
    async (datasetId: string) => {
      // A hosted guest publishes nothing to the Data Catalog every account
      // reads: it is told to sign in before any dataflow is made for it.
      if (hostedGuest) {
        showToast(hostedGuestSignInNote("publish datasets"), "warning");
        return;
      }
      const id = await dataflowIdFor();
      if (!id) return;
      setPublishingId(datasetId);
      try {
        const published = await datasetCatalogApi.publishDataset(datasetId, {
          dataflowId: id,
          liveOutputs,
        });
        setDataflowDatasets((prev) => {
          const next = prev.filter((row) => {
            const rowId = row?.datasetId || row?.id;
            return rowId !== datasetId && rowId !== published.id;
          });
          const isComputed = Boolean(published.producerNodeId);
          const ref: Record<string, unknown> = {
            datasetId: published.id,
            dirName: published.dirName,
            origin: isComputed ? "computed" : "imported",
            installedAt: new Date().toISOString(),
            publishedToHub: true,
          };
          if (published.producerNodeId) ref.producerNodeId = published.producerNodeId;
          return [...next, ref];
        });
        // Single refresh event; this hook's own listener does the reload (#178).
        notifyDatasetCatalogRefresh();
        showToast(
          "Dataset published to Data Catalog.",
          "success",
          viewDatasetDetailsToast(openDetails, published.id),
        );
      } catch (err) {
        // The listing is read again: a publish the server answers with an
        // error may still have published the dataset, as when this
        // dataflow's list of its datasets could not be updated now.
        notifyDatasetCatalogRefresh();
        showToast((err as Error)?.message || "Could not publish dataset.", "error");
      } finally {
        setPublishingId(null);
      }
    },
    [hostedGuest, dataflowIdFor, liveOutputs, setDataflowDatasets, showToast, openDetails],
  );

  const performUnpublish = useCallback(
    async (dataset: DatasetCatalogItem) => {
      const title = datasetDisplayTitle(dataset);
      setBusyId(dataset.id);
      try {
        const id = await ensureProjectId();
        await datasetCatalogApi.unpublishDataset(dataset.id, { dataflowId: id });
        setDataflowDatasets((prev) =>
          prev.map((row) => {
            const rowId = row?.datasetId || row?.id;
            if (rowId !== dataset.id) return row;
            const isComputed = Boolean(row?.producerNodeId ?? dataset.producerNodeId);
            if (isComputed) {
              return { ...row, origin: "computed", publishedToHub: false };
            }
            return { ...row, origin: "imported", publishedToHub: false };
          }),
        );
        // Single refresh event; this hook's own listener does the reload (#178).
        notifyDatasetCatalogRefresh();
        showToast(
          `${title} unpublished from the Data Catalog.`,
          "success",
          viewDatasetDetailsToast(openDetails, dataset.id, { fallbackDataset: dataset }),
        );
      } catch (err) {
        showToast((err as Error)?.message || "Could not unpublish dataset.", "error");
      } finally {
        setBusyId(null);
      }
    },
    [ensureProjectId, setDataflowDatasets, showToast, openDetails],
  );

  const onUnpublish = useCallback(
    (dataset: DatasetCatalogItem) => {
      const title = datasetDisplayTitle(dataset);
      setConfirmAction({
        title: `Unpublish ${title}?`,
        body: `Unpublish ${title} from the Data Catalog?\n\nThis removes the catalog listing. Copies already added to dataflows are not removed.`,
        confirmLabel: "Unpublish",
        destructive: true,
        run: () => performUnpublish(dataset),
      });
    },
    [performUnpublish],
  );

  const performDelete = useCallback(
    async (dataset: DatasetCatalogItem) => {
      const title = datasetDisplayTitle(dataset);
      // A layer group's card deletes each of its layers with the call a
      // single dataset's Delete makes, one after another (`datasetIdsOf`). The
      // first that does not go stops the rest; those deleted before it still
      // leave this dataflow's refs, and the listing is read again.
      const gone: string[] = [];
      const removedFrom = new Set<string>();
      const forgetGone = () => {
        const removed = new Set([dataset.id, ...gone].map(String));
        setDataflowDatasets((prev) =>
          prev.filter((row) => !removed.has(String(row?.datasetId || row?.id))),
        );
      };
      setBusyId(dataset.id);
      try {
        for (const id of datasetIdsOf(dataset)) {
          const result = await datasetCatalogApi.deleteDataset(id);
          if (result?.deleted === false) {
            // Partial failure (#173): refs were stripped but locked files kept
            // the folder alive, so the row stays and the toast says so.
            if (gone.length > 0) forgetGone();
            notifyDatasetCatalogRefresh();
            showToast(
              `Could not fully delete ${title}: some of its files are still in use. Close anything using them and try again.`,
              "error",
            );
            return;
          }
          gone.push(id);
          for (const flow of result?.removedFrom ?? []) removedFrom.add(flow);
        }
        forgetGone();
        // Single refresh event; this hook's own listener does the reload (#178).
        notifyDatasetCatalogRefresh();
        const n = removedFrom.size;
        showToast(
          n > 0
            ? `Deleted ${title} from your Data Catalog (removed from ${n} project${n === 1 ? "" : "s"}).`
            : `Deleted ${title} from your Data Catalog.`,
          "success",
        );
      } catch (err) {
        if (gone.length > 0) {
          forgetGone();
          notifyDatasetCatalogRefresh();
        }
        showToast((err as Error)?.message || "Could not delete dataset.", "error");
      } finally {
        setBusyId(null);
      }
    },
    [setDataflowDatasets, showToast],
  );

  const onDelete = useCallback(
    async (dataset: DatasetCatalogItem) => {
      // The dataset is in the one store every hosted guest reads, so such a
      // guest is told to sign in, and nothing is asked or sent.
      if (hostedGuest) {
        showToast(hostedGuestSignInNote("delete datasets"), "warning");
        return;
      }
      const title = datasetDisplayTitle(dataset);
      // Delete strips the dataset's references per DATA FLOW (across all
      // projects), so warn with the affected-dataflow count fetched up front —
      // consumerNodeCount both under-warns (installed in 3 projects, wired to
      // 0 nodes) and over-warns (5 nodes in one project) (#177). Fall back to
      // the node-count wording only if the usage lookup fails.
      let usageNote = "";
      try {
        // The usage of each dataset the Delete deletes (`datasetIdsOf`): a
        // layer group's layers, each read as a single dataset's is.
        const usage = await usageOf(datasetIdsOf(dataset));
        if (usage.length > 0) {
          const nodeCount = usage.reduce((sum, u) => sum + (u.nodeCount ?? 0), 0);
          const nodeNote =
            nodeCount > 0
              ? ` (consumed by ${nodeCount} node${nodeCount === 1 ? "" : "s"})`
              : "";
          usageNote = `\n\nIt is used in ${usage.length} dataflow${usage.length === 1 ? "" : "s"}${nodeNote}; its references there will be removed.`;
        }
      } catch {
        const usageCount = dataset.consumerNodeCount ?? 0;
        if (usageCount > 0) {
          usageNote = `\n\nIt is referenced by ${usageCount} node${usageCount === 1 ? "" : "s"} across your projects; those references will be removed.`;
        }
      }
      // A node's saved output: deleting it deletes the dataflow's result too
      // (`projects/services.forget_saved_output` on the server).
      const resultNote =
        dataset.origin === "computed" && dataset.producerNodeId
          ? `\n\nIt holds the saved result of ${title} in ${dataset.producerDataflowName || "its dataflow"}; ` +
            `that node opens with no result until it runs again.`
          : "";
      // The prefetch above runs *before* the dialog opens, so the body is
      // complete the moment it appears rather than filling in under the user.
      setConfirmAction({
        // Same sentence the projects page asks, for the same act: both surfaces
        // used to word the verb differently once the button copy converged on
        // plain "Delete" (#285). The permanence moved off the button, so it has
        // to be somewhere - and the title is where the projects page already
        // put it.
        title: `Permanently delete "${title}"?`,
        // The every-dataflow scope is stated unconditionally. It used to depend
        // on `usageNote`, which is empty whenever the usage lookup returns
        // nothing or fails — so the case where the user knows least about the
        // blast radius was the case that said least about it.
        body:
          `Delete ${title} from your Data Catalog?\n\n` +
          `This deletes the dataset itself, and removes it from every dataflow ` +
          `that uses it, not just this one.` +
          usageNote +
          resultNote +
          // The live-store scope and the operator's backup posture, in the one
          // sentence every permanent-deletion confirmation carries. The title
          // now claims permanence, so the body has to qualify it exactly as
          // the projects page's does.
          `\n\n${permanentDeletionNotice()}`,
        // Plain "Delete": the projects page dropped its "forever" when Archive
        // went (#261), and one destructive verb across both surfaces beats two
        // wordings for the same act (#285). The permanence is stated in the
        // body above, which is where it belongs.
        confirmLabel: "Delete",
        destructive: true,
        run: () => performDelete(dataset),
      });
    },
    [performDelete, hostedGuest, showToast],
  );

  // The shared pathway, which the Data Catalog PAGE header calls too. It used
  // to live inline here; the page then grew its own copy, and two surfaces
  // doing the same register-plus-notify-plus-count began drifting apart.
  const { importFile: runDatasetImport } = useDatasetImport({
    importDataset: catalog.importDataset,
    showToast,
    openDatasetDetails: openDetails,
    onBegin: (key, label) => beginPendingInstall({ key, label }),
    onEnd: (key) => endPendingInstall(key),
  });

  const onPickImport = useCallback(
    async (file: File) => {
      // Only the drawer paints a busy row; the shared hook owns the in-flight
      // guard and the placeholder.
      setBusyId("import");
      try {
        await runDatasetImport(file);
      } finally {
        setBusyId(null);
      }
    },
    [runDatasetImport],
  );

  const handleDatasetDragStart = useCallback(
    (dataset: DatasetCatalogItem, event: DragEvent<HTMLElement>) => {
      writeDatasetDragData(event.dataTransfer, beginDatasetDrag(dataset));
    },
    [],
  );

  const handleDatasetDragEnd = useCallback(() => {
    endDatasetDrag();
  }, []);

  const openDatasetDetails = useCallback(
    (dataset: DatasetCatalogItem) => openDetails(dataset.id, { fallbackDataset: dataset }),
    [openDetails],
  );

  return {
    fileInputRef,
    // The dataflow the drawer is of, the one its listing and its In project
    // tab read, so a card's in-project state agrees with the tab that listed
    // it. Its Add, Remove and Publish save through the flow state instead.
    projectId: dataflowId,
    tab,
    setTab,
    search,
    setSearch,
    sort,
    setSort,
    pinned,
    setPinned,
    busyId,
    publishingId,
    liveOutputs,
    catalog,
    items,
    pendingInstalls,
    tabInstalledCount,
    tabComputedCount,
    startUiTransition,
    onInstall,
    onUninstall,
    onPublish,
    onUnpublish,
    onDelete,
    onPickImport,
    handleDatasetDragStart,
    handleDatasetDragEnd,
    openDatasetDetails,
    confirmAction,
    dismissConfirm: useCallback(() => setConfirmAction(null), []),
  };
}
