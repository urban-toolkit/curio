import React, { useCallback, useEffect, useMemo, useState, useRef, useSyncExternalStore } from "react";
import { refreshPackageRegistry } from "../../../registry/packageRegistryBootstrap";
import { useFlowContext } from "../../../providers/FlowProvider";
import { installingRevision, isBeingInstalled, subscribeToInstalling } from "../../../registry/installingPackages";
import {
  getOwnersCopies,
  registeredPackage,
  registryRevision,
  subscribeToRegistry,
} from "../../../registry/nodeRegistry";
import { BUILTIN_PACKAGE_ID } from "../../../registry/packageKeys";
import { isRegistryReady, subscribeToRegistryReady } from "../../../registry/registryReadiness";
import type { NodePackageMeta } from "../../../registry/types";
import { useToastContext } from "../../../providers/ToastProvider";
import {
  applyProjectLockfile,
  getPackagesRevision,
  setCurrentProjectPackages,
} from "../../../registry/projectPackagesStore";
import {
  catalogAndOwnPackages,
  isNewerPackageVersion,
  matchesSearch,
  nodesNamingModelInCodeOnly,
  packagesApi,
  restartNotice,
  sortPackages,
  usePackageAddRequests,
  usePackageCatalog,
  withRestartNotice,
} from "../../../services/packages";
import { codeOnlyDataflows, codeOnlyWarning } from "../../../services/codeOnlyUsage";
import type {
  DrawerTab,
  PackageAddRequest,
  PackageKind,
  PackagePayload,
  ProjectSaveAction,
  SortMode,
} from "../../../services/packages";
import { hostedGuestSignInNote, useHostedGuest } from "../../apiSettings/useHostedGuest";
import type { CatalogItemKind } from "../../catalog/CatalogKindVisuals";
import { InstallPermissionsDialog } from "./InstallPermissionsDialog";
import { DrawerHeader } from "./DrawerHeader";
import { DrawerTabs } from "./DrawerTabs";
import { usePackageArchiveImport } from "../../../providers/packages/usePackageArchiveImport";
import { PackageDetailModal } from "./PackageDetailModal";
import { PackageSearchRow } from "./PackageSearchRow";
import { PackageCard } from "./PackageCard";
import { MissingPackageCard } from "./MissingPackageCard";
import { listedPackageRow } from "./listedPackageRow";
import { EnvNote } from "./EnvNote";
import { DrawerFooter } from "./DrawerFooter";
import footerStyles from "./DrawerFooter.module.css";
import { NodeFromFunctionModal } from "../editing/NodeFromFunctionModal";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faFileCode } from "@fortawesome/free-solid-svg-icons";
import shell from "./CatalogDrawerShell.module.css";
import { useDrawerDragThrough } from "./useDrawerDragThrough";
import { pinnedDrawer } from "./pinnedDrawer";
import styles from "./NodeCatalogDrawer.module.css";
import { answerEscape, escapeAnswered, isTopDrawer } from "../../ModalShell";
import ConfirmDialog from "../../ConfirmDialog";
import { EditorRequestsSection } from "../../catalog/EditorRequestsSection";
import { useAskForPackage } from "../useAskForPackage";


export interface NodeCatalogDrawerProps {
  /** When true, scrim fades in and the panel slides in from the right. */
  presented: boolean;
  onRequestClose: () => void;
  /** Called once the exit transition finishes (or immediately when motion is reduced). */
  onExitComplete: () => void;
  /** Seeds the search box on open, so a caller that already knows which
   *  package the user needs can land them on it (#233). */
  initialSearch?: string;
  /** Which catalog this drawer is: the Node Catalog (`node`, the default) or
   *  the Model Catalog (`model`), the same drawer over model packages. */
  packageKind?: PackageKind;
}

const BUILTIN_PACKAGE_DIR = `${BUILTIN_PACKAGE_ID}@1`;

/** What each catalog's drawer says; everything else is the same drawer. */
const DRAWER_COPY: Record<PackageKind, {
  title: string;
  titleId: string;
  subtitle: string;
  kindIcon: CatalogItemKind;
  rootAttribute: string;
  searchPlaceholder?: string;
  sortAriaLabel?: string;
  loading: string;
  noneInProject: string;
  noneMatch: string;
  /** What it lists, as an Add, Remove or Import names it. */
  items: string;
}> = {
  node: {
    title: "Node Catalog",
    titleId: "node-catalog-drawer-title",
    subtitle: "Node packages available in this project.",
    kindIcon: "package",
    rootAttribute: "data-curio-node-catalog-drawer",
    loading: "Loading packages…",
    noneInProject: "No packages added to this project yet.",
    noneMatch: "No packages match the current filters.",
    items: "packages",
  },
  model: {
    title: "Model Catalog",
    titleId: "model-catalog-title",
    subtitle: "Model packages available in this project. Drag a model onto the canvas to add its node, or onto a node to swap its model.",
    kindIcon: "model",
    rootAttribute: "data-curio-model-catalog-drawer",
    searchPlaceholder: "Search models, publishers, tags…",
    sortAriaLabel: "Sort models",
    loading: "Loading models…",
    noneInProject: "No models added to this project yet.",
    noneMatch: "No models match the current filters.",
    items: "models",
  },
};

/**
 * The in-canvas Node Catalog drawer (memo dev/143, F4): a rendering surface over
 * THE catalog hook. Its catalog state — listing, the install review, install /
 * uninstall, busy keys, the error banner, the restart notice — lives in
 * `usePackageCatalog({ kind: "project" })`, shared with the Node Catalog page;
 * this file keeps only presentation state (tab, search, sort, pin, the detail
 * modal and the confirmation slot) and the render tree, which is unchanged.
 *
 * The Model Catalog drawer is this drawer with `packageKind="model"`: the same
 * tabs, Add, Remove, Import, details and restart notice, over model packages.
 */
export const NodeCatalogDrawer: React.FC<NodeCatalogDrawerProps> = ({
  presented,
  onRequestClose,
  onExitComplete,
  initialSearch = "",
  packageKind = "node",
}) => {
  const copy = DRAWER_COPY[packageKind];
  const drawerRef = useRef<HTMLElement>(null);
  const dragThrough = useDrawerDragThrough();

  // The drawer is *per-project*: Install/Uninstall write to the current
  // project's lockfile (see docs/NODE-CATALOG.md).
  const {
    projectId, projectName, packages: projectPackages, ensureProjectId: keepDataflow, projectDirty, whenChangesKept, nodes,
    viewerMode,
  } = useFlowContext();
  const { showToast } = useToastContext();
  const hostedGuest = useHostedGuest();

  const [tab, setTab] = useState<DrawerTab>("browse");
  const [detailPkg, setDetailPkg] = useState<PackagePayload | null>(null);
  const [search, setSearch] = useState(initialSearch);
  const [sort, setSort] = useState<SortMode>("new");
  const [pinned, setPinned] = useState(false);
  const pin = pinnedDrawer(pinned);
  const [functionOpen, setFunctionOpen] = useState(false);
  // One slot for whichever confirmation is open (#197). The two destructive
  // actions here are mutually exclusive from the user's point of view, and a
  // single slot keeps the "what am I confirming" state next to the copy.
  const [confirmAction, setConfirmAction] = useState<{
    title: string; body: string; confirmLabel: string; run: () => Promise<void>; destructive?: boolean;
  } | null>(null);

  /**
   * A dataflow is created on its FIRST SAVE, so every lockfile write (Install,
   * Remove, Import) makes it first when there is no id (#220); the hook owns
   * the sequencing and reports a refusal. Mirrors ``useDatasetCatalogDrawer``.
   * One create at a time: beside one already out (after a run) it would make
   * a second dataflow. A hosted guest cannot save one, so it is told to sign
   * in instead, in the words of the action that asked.
   */
  const onEnsureProject = useCallback(async (action: ProjectSaveAction = "add") => {
    if (hostedGuest) {
      showToast(hostedGuestSignInNote(`${action} ${copy.items}`), "warning");
      return null;
    }
    return keepDataflow();
  }, [keepDataflow, hostedGuest, showToast, copy.items]);

  /** memo dev/101: when the backend's lockfile differs from the mirror, the
   *  palette/registry must follow — not only the drawer's pill. */
  const onProjectLockfile = useCallback(async (packages: string[], token: unknown) => {
    if (applyProjectLockfile(packages, token as number)) {
      await refreshPackageRegistry();
    }
  }, []);

  // On the owner's dataflow, an invited editor's Add of a package or a model
  // asks her to add it (`useAskForPackage`): her review applies it. A card he
  // drops on her canvas asks her too, and makes its node at once
  // (`usePackageCardDrop`).
  const askForPackage = useAskForPackage();

  const {
    installed, catalogByDir, catalog, catalogPublishedDirs, busy, cardActionDir, actionError, restartNoticeText,
    installCandidate, installMode, conflictReport, waitingForProject, effectiveProjectId, ensureProjectId, kindOfDir,
    loaded, loadFailed, reload, reportActionError, dismissActionError, dismissRestartNotice,
    probeInstall: onInstall,
    probeUpdate: onUpdate,
    confirmInstall: confirmCatalogInstall,
    cancelInstall,
    uninstallFromProject: performUninstall,
  } = usePackageCatalog({
    scope: { kind: "project", projectId },
    packageKind,
    showToast,
    onEnsureProject,
    beforeReload: getPackagesRevision,
    onProjectLockfile,
    onInstalledToProject: setCurrentProjectPackages,
    refreshRegistry: refreshPackageRegistry,
    logLabel: "NodeCatalogDrawer",
  });

  const onAdd = useCallback((pkg: PackagePayload) => {
    if (!askForPackage) {
      void onInstall(pkg);
      return;
    }
    setConfirmAction({
      title: `Ask to add ${pkg.name}?`,
      body: `Ask the dataflow's owner to add ${pkg.name} to this dataflow? It is added once the owner applies your request.`,
      confirmLabel: "Ask the owner",
      destructive: false,
      run: async () => {
        await askForPackage({ dirName: pkg.dirName, name: pkg.name }, { add: true });
      },
    });
  }, [askForPackage, onInstall]);

  /** dirNames the current project has declared in its lockfile. Drives the
   * Install vs Uninstall affordance per card. */
  const projectInstalledDirs = useMemo(
    // Follows the ONE lockfile store in every case: ``ProjectLoader`` seeds an
    // unsaved dataflow's scope from the account defaults, so this never fetches
    // them itself (that made the drawer a second source of truth that could
    // disagree with the palette). The builtin package is added unconditionally,
    // as the palette filter does (``inDataflowScope``): it is in every dataflow
    // by construction, so its absence can only mean "the lockfile has not
    // arrived yet", which used to render an "Add" button for something present
    // and un-removable.
    //
    // The lockfile names packages of both kinds; each drawer counts and lists
    // its own (a package neither listing knows is a node package, the
    // manifest's default).
    () => new Set(
      [...projectPackages, BUILTIN_PACKAGE_DIR].filter((dirName) => kindOfDir(dirName) === packageKind),
    ),
    [projectPackages, kindOfDir, packageKind],
  );

  /** dirNames in the user store (for the "Installed" tab listing + update detection). */
  const userStoreDirs = useMemo(
    () => new Set(installed.map((p) => p.dirName)),
    [installed],
  );

  // A package can reach the account while this drawer is open, and Curio
  // installs by itself what an opened dataflow lists: `hasCopy` and
  // `isInstalling` ask each.
  useSyncExternalStore(subscribeToRegistry, registryRevision);
  useSyncExternalStore(subscribeToInstalling, installingRevision);

  // Someone else's dataflow draws its nodes from its owner's copies, and only
  // the owner takes a package off it.
  const someoneElses = viewerMode === "shared";

  /** The package as the registry holds it: the account's copy, or on someone
   *  else's dataflow the owner's. The registry can still hold an owner's copy
   *  from a dataflow that was left, which is none of the account's. */
  const registered = (dirName: string): NodePackageMeta | undefined => {
    const [packageId, major] = dirName.split("@");
    const held = registeredPackage(packageId, Number(major));
    return held?.ownersCopy && !someoneElses ? undefined : held;
  };
  const hasCopy = (dirName: string): boolean =>
    userStoreDirs.has(dirName) || registered(dirName) !== undefined;

  /**
   * Whether the dataflow lists the package and the account has no copy of it,
   * as after an install that failed when the dataflow opened: its nodes cannot
   * draw. Someone else's dataflow brings its owner's copy, and a hosted
   * guest's account takes no package.
   */
  const lacksCopy = (dirName: string): boolean =>
    !hostedGuest && !someoneElses && projectInstalledDirs.has(dirName) && !hasCopy(dirName);
  /** Whether Curio is bringing that copy by itself, which it can from the
   *  catalog alone: the card says so in place of Install. */
  const isInstalling = (dirName: string): boolean => {
    const [packageId, major] = dirName.split("@");
    return lacksCopy(dirName) && catalogByDir.has(dirName) && isBeingInstalled(packageId, Number(major));
  };
  /** The card offers Install beside Remove. */
  const needsInstall = (dirName: string): boolean => lacksCopy(dirName) && !isInstalling(dirName);

  // What the open review does, read as it opens: once its own install lands,
  // the account has the package while the review still shows.
  const reviewInstalls = useMemo(
    () => installCandidate !== null && needsInstall(installCandidate.dirName),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [installCandidate],
  );

  useEffect(() => {
    if (!presented) return;
    drawerRef.current?.focus();
  }, [presented]);

  const handleDrawerTransitionEnd = useCallback(
    (e: React.TransitionEvent<HTMLElement>) => {
      if (e.target !== drawerRef.current) return;
      if (e.propertyName !== "transform") return;
      if (presented) return;
      onExitComplete();
    },
    [onExitComplete, presented],
  );

  useEffect(() => {
    if (!presented) return;
    const onKey = (ev: KeyboardEvent) => {
      // Defer to any open modal, or a drawer opened over this one (see
      // ModalShell's stack), the Escape it closed on included.
      if (escapeAnswered(ev)) return;
      if (!isTopDrawer(drawerRef.current)) return;
      // ...and to the pin. This used to close a pinned drawer, discarding the
      // pin the user had just set - the Agent drawer already honoured it.
      if (ev.key === "Escape" && !pinned) {
        answerEscape(ev);
        onRequestClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [presented, pinned, onRequestClose]);

  const filteredCatalog = useMemo(
    // Browse all: the shared catalog and the account's own packages (imported,
    // published or downloaded), which no catalog lists, so any of them can be
    // added to this dataflow. The Node Catalog page lists the same rows.
    () => sortPackages(catalogAndOwnPackages(catalog, installed).filter((p) => matchesSearch(p, search)), sort),
    [catalog, installed, search, sort],
  );

  const filteredInstalled = useMemo(
    // "Installed" in the drawer = installed in THIS project, not in the user store.
    () => installed.filter(
      (p) => projectInstalledDirs.has(p.dirName) && matchesSearch(p, search),
    ),
    [installed, projectInstalledDirs, search],
  );

  // A card of this drawer dropped on the canvas, whose package the dataflow
  // has not added: the same Add as the card's button, and the node once the
  // package is added.
  const takeAddRequest = useCallback((request: PackageAddRequest) => {
    if (request.kind !== packageKind) return false;
    const pkg = catalogAndOwnPackages(catalog, installed).find((p) => p.dirName === request.dirName);
    if (!pkg) return false;
    void onInstall(pkg, { onAdded: request.onAdded });
    return true;
  }, [packageKind, catalog, installed, onInstall]);
  usePackageAddRequests(takeAddRequest, presented);

  // The shared import pathway the Node Catalog PAGE header calls too, so the
  // two surfaces cannot drift; the drawer alone has a lockfile to land it in.
  const [importBusy, setImportBusy] = useState(false);
  const [importRestartNotice, setImportRestartNotice] = useState<string | null>(null);
  const { importArchive } = usePackageArchiveImport({
    // Carries the id an auto-save minted before the prop re-rendered (#220).
    projectId: effectiveProjectId,
    reload,
    onError: reportActionError,
    onInstalledToProject: setCurrentProjectPackages,
    onImported: (_pkg, notice, restart) => {
      if (notice) showToast(withRestartNotice(notice, restart), "error");
      else if (restart?.libs?.length) setImportRestartNotice(restartNotice(restart));
    },
  });

  const onPickArchive = useCallback(
    async (file: File) => {
      // Save first, so the import lands in THIS dataflow's lockfile and not
      // only in the account store (the "not scoped to a project" half of #220).
      const intoProjectId = await ensureProjectId("Couldn't save dataflow before importing", "import");
      if (intoProjectId === null) {
        return;
      }
      // The drawer's own busy/error chrome; the shared hook owns the call.
      setImportBusy(true);
      try {
        // Hand the id over rather than letting the hook read the one it
        // captured when it rendered. When the save above is what minted it,
        // that captured value is still null and the hook skipped
        // ``installToProject`` entirely: the package landed in the account
        // store and never in this dataflow's lockfile, so it never reached
        // the palette (#340). ``performInstall`` reads the ref at call time
        // for the same reason; this path used to be the odd one out.
        await importArchive(file, intoProjectId);
      } catch (err) {
        // Every other action in this drawer reports through here; this one
        // used to have only a `finally`, so anything thrown after the upload
        // became an unhandled rejection. Both `finally` blocks then tidied the
        // UI back to its resting state, leaving a failed import that looked
        // exactly like a successful one: no toast, no error chrome, the footer
        // button back to "Import package", and the package in the account
        // store but not in the lockfile. That is unreadable for a user and it
        // is why #340 could only ever be seen as an e2e waiting out its
        // timeout on an install request nobody could prove was sent.
        reportActionError(`Couldn't import ${file.name}`, err);
      } finally {
        setImportBusy(false);
      }
    },
    [ensureProjectId, importArchive, reportActionError],
  );

  /**
   * On the owner's dataflow, an invited editor's Import package: the archive's
   * package goes into his own account, as a file he drops goes into his Data
   * Catalog, and asks her to add it. His canvas saves no dataflow of his, so
   * nothing lands in a lockfile here. A throw after the upload is reported, as
   * `onPickArchive` reports it.
   */
  const importAndAskTheOwner = useCallback(
    async (file: File) => {
      if (!askForPackage) return;
      setImportBusy(true);
      try {
        const imported = await importArchive(file, null);
        if (imported) {
          await askForPackage({ dirName: imported.package.dirName, name: imported.package.name }, { add: true });
        }
      } catch (err) {
        reportActionError(`Couldn't import ${file.name}`, err);
      } finally {
        setImportBusy(false);
      }
    },
    [askForPackage, importArchive, reportActionError],
  );

  /**
   * The dataflows whose nodes name the model in their code alone, which the
   * Remove names, as the Data Catalog's names those that load a dataset in
   * code. A node that does keeps nothing: nothing rewrites node code on
   * removal, so that code stays behind. A node of the package, or one bound
   * to its model (`modelRefs`), keeps it, and the backend refuses the removal
   * while one is on this canvas.
   *
   * This dataflow is read from its canvas, which may hold edits not saved
   * yet: its lockfile entry is the one going, so its saved row would count
   * it as kept. Every other one comes from the usage read, as saved. The
   * Data Catalog's Remove names them through the same code
   * (`codeOnlyDataflows`).
   */
  const modelCodeOnlyUsers = useCallback(
    (pkg: PackagePayload): Promise<string[]> =>
      codeOnlyDataflows(
        {
          id: projectId,
          name: projectName,
          inCodeOnly: nodesNamingModelInCodeOnly(nodes ?? [], pkg.packageId).length > 0,
        },
        () => packagesApi.usage(pkg.dirName),
      ),
    [nodes, projectName, projectId],
  );

  const onUninstall = async (pkg: PackagePayload) => {
    // A copy Curio is installing may be there by the time the question is
    // answered.
    const inAccount = hasCopy(pkg.dirName) || isInstalling(pkg.dirName);
    const codeWarning = codeOnlyWarning(
      packageKind === "model" && inAccount ? await modelCodeOnlyUsers(pkg) : [],
      "model",
      () => "That code is left as it is, and fails once the model leaves your account.",
    );
    // No `projectId` guard: an unsaved dataflow saves itself on confirm (the
    // hook's ``uninstallFromProject``). Guarding here hid the action entirely.
    setConfirmAction({
      title: `Remove ${pkg.name}?`,
      // The second paragraph states the condition rather than guessing the
      // outcome: `prune_unreferenced_packages` deletes the store copy and drops
      // it from defaults only when no other dataflow's lockfile still names it
      // and no package that stays in the store needs it, and uninstalls only
      // libraries Curio installed for it that nothing else asks for, from the
      // account's own environment.
      body:
        `Remove ${pkg.name} (${pkg.dirName}) from this project?\n\n` +
        (inAccount
          ? `If no other dataflow uses it and no other package needs it, it is also ` +
            `deleted from your account, and Python libraries Curio installed for it ` +
            `alone may be uninstalled from your environment. Libraries that were ` +
            `already installed, or that another package or your Installed libraries ` +
            `list uses, stay.`
          : "Your account has no copy of it, so nothing else changes.") +
        codeWarning,
      confirmLabel: "Remove",
      run: () => performUninstall(pkg),
    });
  };
  const onRemove = someoneElses ? undefined : (pkg: PackagePayload) => void onUninstall(pkg);

  // In project: the account's row of each package the dataflow lists, then the
  // catalog's of each other one, then one of the registry's for each that
  // neither listing has and the registry holds: the owner's copy on someone
  // else's dataflow, or one that reached the account since the listing.
  const inAListing = (dirName: string): boolean => userStoreDirs.has(dirName) || catalogByDir.has(dirName);
  const inNoListing = loaded
    ? Array.from(projectInstalledDirs).filter((dirName) => dirName !== BUILTIN_PACKAGE_DIR && !inAListing(dirName))
    : [];
  const shown = (rows: PackagePayload[]): PackagePayload[] =>
    sortPackages(rows.filter((p) => matchesSearch(p, search)), sort);
  const ownersCopies = someoneElses ? getOwnersCopies() : null;
  const registryRows = inNoListing.flatMap((dirName) => {
    const held = registered(dirName);
    // A package of the owner's that defines no node is in their listing alone.
    return held ? [listedPackageRow(dirName, held)] : (ownersCopies ?? []).filter((p) => p.dirName === dirName);
  });
  const inProject = [
    ...filteredInstalled,
    ...filteredCatalog.filter((p) => projectInstalledDirs.has(p.dirName) && !userStoreDirs.has(p.dirName)),
    ...shown(registryRows),
  ];

  // Last, those nobody has, which only listings that were read can tell, the
  // owner's too on someone else's dataflow. One the dataflow has just gained
  // may still be on its way to the registry or to the account's listing, so its
  // row waits while either is read; a row that is there already stays.
  const registryReady = useSyncExternalStore(subscribeToRegistryReady, isRegistryReady, () => false);
  const lookedFor = registryReady && !importBusy;
  const missingDrawn = useRef<string[]>([]);
  const unread = loadFailed || (someoneElses && ownersCopies === null);
  const missing = unread ? [] : inNoListing.filter(
    (dirName) =>
      !registryRows.some((p) => p.dirName === dirName) && (lookedFor || missingDrawn.current.includes(dirName)),
  );
  useEffect(() => {
    missingDrawn.current = missing;
  });
  const missingRows = shown(missing.map((dirName) => listedPackageRow(dirName)));

  /** A tab with no card: only listings that arrived can say *why*, as on the
   *  catalog's page. Before then the drawer is loading, and a failed load says
   *  so above. */
  const noCards = (why: string) =>
    loaded ? (
      <div className={shell.empty}>{why}</div>
    ) : loadFailed ? null : (
      <div className={shell.empty} aria-busy="true">{copy.loading}</div>
    );

  const anyBusy = busy || importBusy;
  // dev/92 B-2: the restart-honesty line (backend-declared, never inferred) from
  // a project install (the hook) or from a sideload (this surface's import path).
  const noticeText = restartNoticeText ?? importRestartNotice;
  const dismissNotice = () => {
    dismissRestartNotice();
    setImportRestartNotice(null);
  };

  return (
    <>
      <div
        className={`${shell.overlayRoot} ${styles.overlayRoot} ${
          presented ? shell.overlayRootPresented : ""
        }`}
        // The drawer stays mounted through its exit slide, and the panel below
        // is a modal dialog while unpinned - so without this it advertises a
        // modal dialog to assistive tech while sliding away. Its two siblings
        // (DatasetCatalogDrawer, AgentCatalogDrawer) have always had it.
        aria-hidden={!presented}
        {...{ [copy.rootAttribute]: "true" }}
        {...dragThrough}
        {...pin.root}
      >
        <button
          type="button"
          className={shell.scrim}
          aria-label={`Close ${copy.title} drawer`}
          onClick={() => {
            if (!pinned) onRequestClose();
          }}
        />
        <aside
          ref={drawerRef}
          className={shell.drawer}
          role="dialog"
          {...pin.panel}
          aria-labelledby={copy.titleId}
          tabIndex={-1}
          data-curio-open-drawer={presented || undefined}
          onTransitionEnd={handleDrawerTransitionEnd}
        >
          <DrawerHeader
            pinned={pinned}
            onPinToggle={() => setPinned((v) => !v)}
            onClose={onRequestClose}
            kind={copy.kindIcon}
            title={copy.title}
            titleId={copy.titleId}
            subtitle={copy.subtitle}
            closeAriaLabel={`Close ${copy.title} drawer`}
          />

          <PackageSearchRow
            search={search}
            sort={sort}
            onSearchChange={setSearch}
            onSortChange={(value) => setSort(value as SortMode)}
            placeholder={copy.searchPlaceholder}
            sortAriaLabel={copy.sortAriaLabel}
          />

          <DrawerTabs
            tab={tab}
            installedCount={projectInstalledDirs.size}
            onChange={setTab}
          />

          <div className={shell.scrollBody}>
            {/* What the dataflow's editors asked its owner to add, of this
                catalog's kind, which she reviews here: nothing while no
                request waits. */}
            <EditorRequestsSection catalog={packageKind} />
            {noticeText ? (
              <div className={styles.noticeBanner} role="status">
                <span className={styles.errorBannerText}>{noticeText}</span>
                <button
                  type="button"
                  className={styles.noticeBannerDismiss}
                  aria-label="Dismiss restart notice"
                  data-tooltip="Dismiss restart notice"
                  onClick={dismissNotice}
                >
                  ×
                </button>
              </div>
            ) : null}
            {actionError ? (
              <div className={shell.errorBanner} role="alert">
                <span className={shell.errorBannerText}>{actionError}</span>
                <button
                  type="button"
                  className={shell.errorBannerDismiss}
                  aria-label="Dismiss error"
                  data-tooltip="Dismiss error"
                  onClick={dismissActionError}
                >
                  ×
                </button>
              </div>
            ) : null}
            {tab === "installed" ? (
              inProject.length + missingRows.length === 0 ? (
                noCards(projectInstalledDirs.size === 0 ? copy.noneInProject : copy.noneMatch)
              ) : (
                /* The SAME card as the Browse tab next door, in the same card
                   list. This tab rendered `MyPackagesList` - a compact
                   dot-and-row list with its own actions - so one drawer showed
                   its two tabs in two visual languages, and neither matched the
                   Data or Agent drawer, which use one card in both of theirs. */
                <div className={shell.cardList}>
                  {inProject.map((pkg) => (
                    <PackageCard
                      key={pkg.dirName}
                      pkg={pkg}
                      isInstalled
                      needsInstall={needsInstall(pkg.dirName)}
                      installing={isInstalling(pkg.dirName)}
                      hasUpdate={
                        catalogByDir.get(pkg.dirName) != null
                        && isNewerPackageVersion(catalogByDir.get(pkg.dirName)!.version, pkg.version)
                      }
                      catalogRow={catalogByDir.get(pkg.dirName)}
                      busy={anyBusy}
                      cardActionDir={cardActionDir}
                      // The details show what a listing says of a package.
                      onOpenDetails={inAListing(pkg.dirName) ? setDetailPkg : undefined}
                      onInstall={(p) => onAdd(p)}
                      onUpdate={(p) => void onUpdate(p)}
                      onUninstall={onRemove}
                      hasProject={Boolean(projectId)}
                    />
                  ))}
                  {missingRows.map((pkg) => (
                    <MissingPackageCard
                      key={pkg.dirName}
                      pkg={pkg}
                      someoneElses={someoneElses}
                      busy={anyBusy}
                      cardActionDir={cardActionDir}
                      onUninstall={onRemove}
                      hasProject={Boolean(projectId)}
                    />
                  ))}
                </div>
              )
            ) : (
              <>
                {filteredCatalog.length === 0 ? (
                  noCards(copy.noneMatch)
                ) : (
                  <div className={shell.cardList}>
                    {filteredCatalog.map((pkg) => {
                      // "Installed" in the drawer means "in this project's
                      // lockfile" — the user-store presence is irrelevant
                      // for the per-project surface. The one exception is
                      // ``curio.builtin@*``: it ships with every Curio
                      // instance and can't be uninstalled, so it's always
                      // "installed" regardless of what the lockfile says
                      // (which matters for unsaved /dataflow/new dataflows
                      // and for legacy projects saved before the lockfile
                      // contract included it).
                      const isBuiltin = pkg.dirName.startsWith("curio.builtin@");
                      const isInstalled = isBuiltin || projectInstalledDirs.has(pkg.dirName);
                      const catalogRow = catalogByDir.get(pkg.dirName);
                      const userStoreRow = userStoreDirs.has(pkg.dirName)
                        ? installed.find((r) => r.dirName === pkg.dirName)
                        : undefined;
                      const hasUpdate =
                        isInstalled
                        && userStoreRow != null
                        && catalogRow != null
                        && isNewerPackageVersion(catalogRow.version, userStoreRow.version);
                      return (
                        <PackageCard
                          key={pkg.dirName}
                          pkg={pkg}
                          isInstalled={isInstalled}
                          needsInstall={needsInstall(pkg.dirName)}
                          installing={isInstalling(pkg.dirName)}
                          hasUpdate={hasUpdate}
                          catalogRow={catalogRow}
                          busy={anyBusy}
                          cardActionDir={cardActionDir}
                          // No publish/unpublish here: account-level decisions
                          // live in the Node Catalog page's detail drawer.
                          onOpenDetails={setDetailPkg}
                          onInstall={(p) => onAdd(p)}
                          onUpdate={(p) => void onUpdate(p)}
                          onUninstall={onRemove}
                          hasProject={Boolean(projectId)}
                        />
                      );
                    })}
                  </div>
                )}
              </>
            )}

            <EnvNote />
          </div>

          <DrawerFooter
            busy={anyBusy}
            onSideload={(file) => void (askForPackage ? importAndAskTheOwner(file) : onPickArchive(file))}
          >
            {/* A node, not a model, is written from a Python function. */}
            {packageKind === "node" ? (
              <button
                type="button"
                className={footerStyles.footerGhost}
                disabled={anyBusy}
                onClick={() => setFunctionOpen(true)}
              >
                <FontAwesomeIcon icon={faFileCode} aria-hidden /> New node from a Python function
              </button>
            ) : null}
          </DrawerFooter>
        </aside>
      </div>

      {packageKind === "node" ? (
        <NodeFromFunctionModal
          show={functionOpen}
          onClose={() => setFunctionOpen(false)}
          onSaved={() => void reload()}
        />
      ) : null}

      {/* The card's "View details". The Node Catalog was the only one of the
          three with no detail view anywhere; `PackageDetailModal` is that view,
          and it shows the FULL node list where this drawer caps it. */}
      {detailPkg ? (
        <PackageDetailModal
          pkg={detailPkg}
          isPublished={catalogPublishedDirs.has(detailPkg.dirName)}
          unsavedChanges={projectDirty}
          whenChangesKept={whenChangesKept}
          onClose={() => setDetailPkg(null)}
        />
      ) : null}

      {installCandidate ? (
        <InstallPermissionsDialog
          pkg={installCandidate}
          conflicts={conflictReport ?? []}
          busy={anyBusy}
          waitingForDataflow={waitingForProject}
          onCancel={cancelInstall}
          onConfirm={() => void confirmCatalogInstall()}
          confirmLabel={installMode === "update" ? "Update" : reviewInstalls ? "Install" : undefined}
          busyLabel={installMode === "update" ? "Updating…" : reviewInstalls ? "Installing…" : undefined}
        />
      ) : null}

      {confirmAction ? (
        <ConfirmDialog
          title={confirmAction.title}
          body={confirmAction.body}
          confirmLabel={confirmAction.confirmLabel}
          destructive={confirmAction.destructive ?? true}
          layer="overlay"
          onCancel={() => setConfirmAction(null)}
          onConfirm={() => {
            const { run } = confirmAction;
            setConfirmAction(null);
            void run();
          }}
        />
      ) : null}
    </>
  );
};
