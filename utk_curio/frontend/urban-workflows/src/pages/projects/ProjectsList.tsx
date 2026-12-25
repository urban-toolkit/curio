import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { permanentDeletionNotice } from "../../services/retentionCopy";
import { CardContextMenu } from "../../components/catalog/CardContextMenu";
import { GUEST_KEPT_LABEL, GUEST_KEPT_TOOLTIP } from "../../components/apiSettings/keptForTheVisit";
import { hostedGuestSignInNote, useHostedGuest } from "../../components/apiSettings/useHostedGuest";
import { projectsApi, ProjectSummary } from "../../api/projectsApi";
import { useToastContext } from "../../providers/ToastProvider";
import { useUserContext } from "../../providers/UserProvider";
import { projectActions, type ProjectActionId } from "./projectActions";
import { notebookToTrill } from "../../NotebookConvertor";
import DataflowThumbnail from "../../components/DataflowThumbnail";
import { CatalogItemStripHeader } from "../../components/catalog/CatalogKindVisuals";
import {
  catalogIsFresh,
  catalogRelativeTime,
} from "../../components/catalog/catalogTimeFormat";
import AppSectionTabs from "../../components/layout/AppSectionTabs";
import { GlobalPageHeader } from "../../components/layout/GlobalPageHeader";
import VersionBadge from "../../components/VersionBadge";
import browseStyles from "../catalog/CatalogBrowseLayout.module.css";
import { CatalogBrowseDrawerBody } from "../catalog/CatalogBrowseDrawerBody";
import { CatalogBrowseDrawerShell } from "../catalog/CatalogBrowseDrawerShell";
import { CatalogPageHeader } from "../catalog/CatalogPageHeader";
import { CatalogRail } from "../catalog/CatalogRail";
import shellStyles from "../catalog/CatalogMasterPage.module.css";
import styles from "./ProjectsBrowseLayout.module.css";
import ConfirmDialog from "../../components/ConfirmDialog";
import PromptDialog from "../../components/PromptDialog";
import DataflowCategoriesDialog from "../../components/projects/DataflowCategoriesDialog";
import { UNREADABLE_FILE_MESSAGE } from "../../utils/dataflowImport";
import { backendUrl } from "../../utils/backendUrl";
import { countLabel } from "../../utils/countLabel";
import { copyDataflow, sayFilesNotCopied } from "../../utils/dataflowCopies";
import { askAgain } from "../../utils/askAgain";
import { mayPassAgain } from "../../utils/authApi";
import { reportHandledError } from "../../utils/clientErrorReporter";
import {
  FACET_SECTIONS,
  allCategoryValues,
  facetEntries,
  facetValues,
  matchesSelection,
  type FacetKey,
  type FacetSelection,
  type HandCategories,
} from "../../utils/dataflowCategories";

type ViewMode = "grid" | "list";
/** Mirrors the sorts projectsApi and `list_for_user` already implement. */
type ProjectSort = "last_opened" | "name" | "created";

/**
 * Where the list stands. Before its first answer the page is `loading`, not an
 * empty account, and a list whose every try failed is `failed`, with the
 * server's reason: the page used to draw both as "No projects yet" (#1274).
 */
type ListState =
  | { status: "loading" }
  | { status: "ready" }
  | { status: "failed"; reason: string };

const SORT_OPTIONS: { value: ProjectSort; label: string }[] = [
  { value: "last_opened", label: "Sort: Recent activity" },
  { value: "name", label: "Sort: Name" },
  { value: "created", label: "Sort: Created" },
];

function formatDate(value: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleDateString();
}

function joined(...parts: (string | false | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

function nodeCount(project: ProjectSummary): number {
  return project.graph_preview?.nodes.length ?? 0;
}

function edgeCount(project: ProjectSummary): number {
  return project.graph_preview?.edges.length ?? 0;
}

/** Whether Curio's own account owns *project*, one of the dataflows it ships. */
function isCurios(project: ProjectSummary): boolean {
  return project.owner === "curio";
}

const HOW_TO_KEEP_A_CHANGE = "You can open and run it. To keep a change, copy it to your account.";

/** The mark of a hosted guest's own new dataflow, which the server keeps
 *  until it starts again; its tooltip says only an account saves one. */
function KeptForTheVisit({ className }: { className: string }) {
  return (
    <span className={className} data-curio-kept-for-visit="true" data-tooltip={GUEST_KEPT_TOOLTIP}>
      {GUEST_KEPT_LABEL}
    </span>
  );
}

/** A card's line under its title: what the dataflow is, and, of one's own, when
 *  it was last opened. One of Curio's has no such date: everyone opens it. */
function cardSub(project: ProjectSummary): string | null {
  if (isCurios(project)) return project.description;
  const opened = project.last_opened_at ? " · " + new Date(project.last_opened_at).toLocaleDateString() : "";
  return (project.description || "Rev " + project.spec_revision) + opened;
}

/** What a card shows: where it came from and what it is about. */
function cardChips(project: ProjectSummary): string[] {
  return [
    ...facetValues(project.categories, "source"),
    ...facetValues(project.categories, "topic"),
  ];
}

/** A drawer info row per category section, omitted when the section is empty. */
function categoryInfoRows(project: ProjectSummary) {
  const rows: { label: string; value: string }[] = [];
  const source = facetValues(project.categories, "source");
  rows.push({ label: "Source", value: source[0] ?? "Your dataflow" });
  for (const { key, label } of FACET_SECTIONS) {
    if (key === "owner" || key === "source" || key === "tags") continue;
    const values = facetValues(project.categories, key);
    if (values.length) rows.push({ label, value: values.join(", ") });
  }
  return rows;
}

const ProjectsList: React.FC = () => {
  const navigate = useNavigate();
  const { showToast } = useToastContext();
  const { user } = useUserContext();
  const hostedGuest = useHostedGuest();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [listState, setListState] = useState<ListState>({ status: "loading" });
  const [viewMode, setViewMode] = useState<ViewMode>("grid");
  const [sort, setSort] = useState<ProjectSort>("last_opened");
  const [search, setSearch] = useState("");
  // Tri-state, like the three catalog browse pages: `undefined` is "nothing
  // chosen yet, fall back to the first card", `null` is "the user closed the
  // drawer". Collapsing those into one value is what let a dismissed drawer
  // come back - see the effect below.
  const [selectedId, setSelectedId] = useState<string | null | undefined>(undefined);
  const [drawerSlotOpen, setDrawerSlotOpen] = useState(false);
  const [contextMenu, setContextMenu] = useState<{ x: number; y: number; project: ProjectSummary } | null>(null);
  // #197: the rename prompt and the delete confirmation are app modals now,
  // each holding the project it was opened for.
  const [renameTarget, setRenameTarget] = useState<ProjectSummary | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ProjectSummary | null>(null);
  const [categoriesTarget, setCategoriesTarget] = useState<ProjectSummary | null>(null);
  // One entry per rail section; sections combine. Empty is "All dataflows".
  const [selection, setSelection] = useState<FacetSelection>({});
  // The project an action is currently running against. A delete can take a
  // while, and the buttons were re-clickable throughout.
  const [busyId, setBusyId] = useState<string | null>(null);
  const importNotebookRef = useRef<HTMLInputElement>(null);

  // The newest list request. An older one that answers late is dropped, and
  // one the page left behind stops asking.
  const listRequest = useRef(0);
  useEffect(() => () => {
    listRequest.current += 1;
  }, []);

  // One request. There used to be a "Recent" tab fetched alongside this one,
  // but it returned the same projects in the same order — its only filter was
  // on ``archived_at``, which no scope varied and #261 removed (#286).
  //
  // A request that got no answer or a server error is asked again (#1274): a
  // server out of open files fails some requests while others pass. A list
  // that still fails keeps the rows already shown, and says why.
  const loadProjects = useCallback(async () => {
    const request = ++listRequest.current;
    const stale = () => request !== listRequest.current;
    try {
      const rows = await askAgain("The dataflow list", () => projectsApi.list({ sort }), mayPassAgain, stale);
      if (stale()) return;
      setProjects(rows);
      setListState({ status: "ready" });
    } catch (err) {
      if (stale()) return;
      const reason = (err as Error | null)?.message || "the server did not answer";
      setListState({ status: "failed", reason });
      reportHandledError(`Couldn't load your dataflows: ${reason}`, (err as Error | null)?.stack ?? "");
    }
  }, [sort]);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  const retryList = () => {
    setListState({ status: "loading" });
    void loadProjects();
  };

  // What the search box leaves; the rail counts and filters within it.
  const searched = useMemo(() => {
    // Trim first, the same normalization the catalog predicates this page's chrome
    // mirrors already do (packageUtils.matchesSearch, agentListUtils.matchesAgentSearch)
    // - so a name pasted with a trailing space still matches (#231). No empty-query
    // short-circuit: `"anything".includes("")` is already true, and keeping the
    // `.filter()` keeps `filtered` a fresh array every render, which is what the
    // tri-state auto-select effect below is written against. A category matches
    // too, so "Autark" finds every dataflow with an Autark node.
    const needle = search.trim().toLowerCase();
    return projects.filter(
      (p) =>
        p.name.toLowerCase().includes(needle) ||
        allCategoryValues(p.categories).some((v) => v.toLowerCase().includes(needle)),
    );
  }, [projects, search]);

  const filtered = useMemo(
    () => searched.filter((p) => matchesSelection(p, selection)),
    [searched, selection],
  );

  const toggleFacet = (key: FacetKey, value: string) =>
    setSelection((prev) => {
      const next = { ...prev };
      if (next[key] === value) delete next[key];
      else next[key] = value;
      return next;
    });

  // "All dataflows" clears every section, so its count is everything searched.
  const allCount = searched.length;
  // Whose dataflows there are to see: Curio's, where it ships some, and the
  // account's, which keep their rows with nothing in them.
  const curioShips = useMemo(() => projects.some(isCurios), [projects]);
  const account = user?.name || user?.username;
  const railSections = useMemo(() => {
    const users = [
      ...(curioShips ? [{ value: "curio", label: "Curio" }] : []),
      { value: "you", label: account ? `${account} (you)` : "You" },
    ];
    return FACET_SECTIONS.map(({ key, label }) => {
      const entries = facetEntries(searched, key, selection);
      if (key !== "owner") return { key, label, entries: entries.map((entry) => ({ ...entry, label: entry.value })) };
      const count = (value: string) => entries.find((entry) => entry.value === value)?.count ?? 0;
      return { key, label, keepsEmpty: true, entries: users.map((row) => ({ ...row, count: count(row.value) })) };
    });
  }, [searched, selection, curioShips, account]);
  const filtering = Object.keys(selection).length > 0;
  // An account with no dataflow of its own yet, asking for its own.
  const noneOfTheirOwn = selection.owner === "you" && curioShips && projects.every(isCurios);

  // Mirrors the catalog browse pages: the first item is selected so the detail
  // drawer arrives populated instead of empty.
  //
  // `null` is honoured as a decision, not treated as "unset". Before, Close set
  // `null` and this effect read it as falsy and re-selected `filtered[0]`; only
  // the dependency array delayed it, so the drawer stayed shut until the next
  // search keystroke, filter click, sort change or post-mutation refetch - and
  // after a rename or a delete it came back on a *different* project than the
  // one the user had been reading.
  useEffect(() => {
    if (filtered.length === 0) {
      setSelectedId(undefined);
      return;
    }
    if (selectedId === null) return;
    if (selectedId != null && filtered.some((p) => p.id === selectedId)) return;
    setSelectedId(undefined);
  }, [filtered, selectedId]);

  const selected = useMemo(() => {
    if (selectedId === null) return null;
    if (selectedId != null) return filtered.find((p) => p.id === selectedId) ?? null;
    return filtered[0] ?? null;
  }, [filtered, selectedId]);

  const openProject = (id: string) => navigate("/dataflow/" + id);

  const performRename = async (project: ProjectSummary, newName: string) => {
    if (!newName || newName === project.name) return;
    try {
      await projectsApi.update(project.id, { name: newName });
      loadProjects();
    } catch (err) {
      console.error("Rename failed:", err);
    }
  };

  const handleRename = (project: ProjectSummary) => setRenameTarget(project);

  const performCategories = async (project: ProjectSummary, hand: HandCategories) => {
    setBusyId(project.id);
    try {
      await projectsApi.update(project.id, { categories: hand });
      loadProjects();
    } catch (err) {
      showToast((err as Error)?.message || "Couldn't save those categories.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleDuplicate = async (project: ProjectSummary) => {
    // A hosted guest saves no dataflow: its Duplicate of one of its own, kept
    // for the visit, is refused here, before anything is sent, as its Save a
    // copy is on the canvas.
    if (hostedGuest) {
      showToast(hostedGuestSignInNote("duplicate dataflows"), "warning");
      return;
    }
    // Where the files of its outputs could not be copied, the copy has none
    // of them, and the toast says why, as Save a copy's does; a refused
    // Duplicate says why too (``copyDataflow``).
    const copy = await copyDataflow(() => projectsApi.duplicate(project.id), showToast, {
      made: `Duplicated "${project.name}"`,
      failed: "Duplicate failed",
    });
    if (copy) loadProjects();
  };

  // Whether the page still shows, for a copy that takes a while to be made.
  const shown = useRef(false);
  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);

  /** Copy one of Curio's dataflows into the account, and open the copy. */
  const handleCopy = async (project: ProjectSummary) => {
    if (busyId === project.id) return;
    if (hostedGuest) {
      showToast(hostedGuestSignInNote("copy dataflows"), "warning");
      return;
    }
    setBusyId(project.id);
    const copy = await copyDataflow(() => projectsApi.duplicate(project.id), showToast, {
      made: `Copied "${project.name}" to your account`,
      failed: "Could not copy the dataflow to your account",
    });
    setBusyId(null);
    // A page left meanwhile stays where it went: the gallery lists the copy.
    if (copy && shown.current) openProject(copy.id);
  };

  const performDelete = async (project: ProjectSummary) => {
    setBusyId(project.id);
    try {
      await projectsApi.delete(project.id);
      loadProjects();
      showToast(`Deleted "${project.name}".`, "success");
    } catch (err) {
      showToast((err as Error)?.message || "Couldn't delete that dataflow.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = (project: ProjectSummary) => setDeleteTarget(project);

  /**
   * Run one action from {@link projectActions}, whichever surface asked.
   *
   * The single dispatch is what keeps the drawer and the context menu in step:
   * they render the same list and call the same thing, so an action cannot
   * behave differently depending on where it was clicked (#221).
   */
  const runProjectAction = (id: ProjectActionId, project: ProjectSummary) => {
    switch (id) {
      case "open":
        openProject(project.id);
        return;
      case "copy":
        void handleCopy(project);
        return;
      case "rename":
        handleRename(project);
        return;
      case "categories":
        setCategoriesTarget(project);
        return;
      case "duplicate":
        void handleDuplicate(project);
        return;
      case "delete":
        handleDelete(project);
        return;
    }
  };

  // Same silence as the canvas's "Load dataflow" had (#238): a notebook that
  // would not parse produced a console line and a projects list that simply did
  // not grow, which reads as the click having missed.
  const handleNotebookImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async (event: ProgressEvent<FileReader>) => {
      let json: Record<string, unknown>;
      try {
        json = JSON.parse(event.target?.result as string) as Record<string, unknown>;
      } catch (err) {
        const detail = err instanceof Error ? err.message : String(err);
        console.error("Failed to import Jupyter notebook:", err);
        showToast(
          `That file is not valid JSON, so it could not be imported (${detail}).`,
          "error",
        );
        return;
      }
      try {
        const trillSpec = await notebookToTrill(json, backendUrl());
        const name = file.name.replace(/\.ipynb$/i, "");
        const made = await projectsApi.create({
          name,
          spec: trillSpec as unknown as Record<string, unknown>,
          outputs: [],
        });
        // The new dataflow lacks each dataset the account adds to all its
        // dataflows whose files could not be copied, and the toast says why,
        // as Duplicate's does (``sayFilesNotCopied``).
        sayFilesNotCopied(made, showToast, `Imported "${made.name || name}"`);
        loadProjects();
      } catch (err) {
        // Was console-only: picking a file and getting no response at all
        // reads as a broken button, and a malformed .ipynb is the common case.
        console.error("Failed to import Jupyter notebook:", err);
        showToast(
          (err as Error)?.message ||
            "That notebook could not be converted into a dataflow.",
          "error",
        );
      }
    };
    reader.onerror = (event: ProgressEvent<FileReader>) => {
      console.error("Error reading notebook file:", event.target?.error);
      showToast(UNREADABLE_FILE_MESSAGE, "error");
    };
    reader.readAsText(file);
  };

  return (
    <div className={shellStyles.pageShell}>
      <input
        type="file"
        accept=".ipynb"
        ref={importNotebookRef}
        style={{ display: "none" }}
        onChange={handleNotebookImport}
        onClick={(e) => { (e.target as HTMLInputElement).value = ""; }}
      />
      <GlobalPageHeader>
        <AppSectionTabs />
      </GlobalPageHeader>

      <div className={joined(browseStyles.page, drawerSlotOpen && browseStyles.pageWithDrawer)}>
        {/* The catalogs' rail, with the sections the owner chose. Whose each
            dataflow is, its source, tags and data types come from the server;
            city, topic and complexity are what each dataflow says it is. */}
        <CatalogRail
          ariaLabel="Filter dataflows"
          all={{
            label: "All dataflows",
            count: allCount,
            active: !filtering,
            onClick: () => setSelection({}),
          }}
          sections={railSections.map((section) => ({
            ...section,
            entries: section.entries.map((entry) => ({
              ...entry,
              active: selection[section.key] === entry.value,
              onClick: () => toggleFacet(section.key, entry.value),
            })),
          }))}
        />

        <main className={browseStyles.browseMain}>
          <CatalogPageHeader
            kind="dataflow"
            iconTitle="Dataflows"
            title="Projects"
            count={filtered.length}
            intro={listState.status === "loading" || curioShips
              ? "Your dataflows and Curio's. Open one to see its results, or start a new one."
              : "Your dataflows. Open one to keep working on it, or start a new one."}
            viewTools={
              <>
                <select
                  className={browseStyles.sortSelect}
                  aria-label="Sort projects"
                  value={sort}
                  onChange={(e) => setSort(e.target.value as ProjectSort)}
                >
                  {SORT_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <div className={styles.viewSwitch}>
                  {(["grid", "list"] as ViewMode[]).map((mode) => (
                    <button
                      key={mode}
                      className={joined(
                        styles.viewButton,
                        viewMode === mode && styles.viewButtonActive
                      )}
                      type="button"
                      onClick={() => setViewMode(mode)}
                    >
                      {mode === "grid" ? "Grid" : "List"}
                    </button>
                  ))}
                </div>
              </>
            }
          >
            <input
              className={browseStyles.hubSearch}
              type="search"
              placeholder="Search projects…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <button
              type="button"
              className={browseStyles.publishButton}
              onClick={() => importNotebookRef.current?.click()}
            >
              Import Jupyter notebook
            </button>
            <button
              type="button"
              className={browseStyles.primaryHeaderButton}
              onClick={() => navigate("/dataflow/new")}
            >
              + New Dataflow
            </button>
          </CatalogPageHeader>

          {listState.status === "failed" ? (
            <div className={browseStyles.browseBanner} role="alert">
              <span>Couldn't load your dataflows: {listState.reason}</span>
              <button
                type="button"
                className={browseStyles.browseBannerDismiss}
                aria-label="Retry"
                data-tooltip="Retry"
                onClick={retryList}
              >
                ↻
              </button>
            </div>
          ) : null}

          {noneOfTheirOwn ? (
            <div className={joined(browseStyles.empty, styles.noneOfYourOwn)}>
              <h2>You have no dataflows of your own yet</h2>
              <p>
                Open one of Curio's to see how it works. Copy it to your account to change it and keep your changes.
              </p>
              <button
                type="button"
                className={browseStyles.primaryHeaderButton}
                onClick={() => {
                  setSelection({ owner: "curio" });
                  setSearch("");
                }}
              >
                See Curio's dataflows
              </button>
            </div>
          ) : filtered.length === 0 ? (
            // Only a list that answered can say there is nothing: before then
            // the page is loading, and a failed one says so above.
            listState.status === "ready" || projects.length > 0 ? (
              <div className={browseStyles.empty}>
                {/* `search.trim()`, matching the needle above: a whitespace-only box
                    is not a filter, so an empty account must not be told its
                    projects were filtered out (#231). */}
                {filtering && projects.length > 0
                  ? "No dataflows match the current filters."
                  : search.trim()
                    ? "No projects match that search."
                    : "No projects yet. Create a new dataflow!"}
              </div>
            ) : listState.status === "loading" ? (
              <div className={browseStyles.empty} aria-busy="true">
                Loading dataflows…
              </div>
            ) : null
          ) : (
            <div className={styles.cardScroll} data-curio-projects-scroll="true">
              <div className={viewMode === "grid" ? styles.cardGrid : styles.cardList}>
                {filtered.map((p) => (
                  <div
                    key={p.id}
                    className={joined(
                      styles.card,
                      viewMode === "list" && styles.cardRow,
                      p.id === selected?.id && styles.cardActive
                    )}
                    data-project-id={p.id}
                    role="button"
                    tabIndex={0}
                    aria-pressed={p.id === selected?.id}
                    onClick={() => setSelectedId(p.id)}
                    onDoubleClick={() => openProject(p.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelectedId(p.id);
                      }
                    }}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      setSelectedId(p.id);
                      setContextMenu({ x: e.clientX, y: e.clientY, project: p });
                    }}
                  >
                    <div className={styles.cardStrip}>
                      <CatalogItemStripHeader
                        kind="dataflow"
                        badge={
                          p.kept_for_visit ? (
                            <KeptForTheVisit className={browseStyles.stripBadgePopular} />
                          ) : isCurios(p) ? (
                            <span className={joined(browseStyles.stripBadgePopular, styles.curiosBadge)}>By Curio</span>
                          ) : (
                            <span className={browseStyles.stripBadgePopular}>
                              Rev {p.spec_revision}
                            </span>
                          )
                        }
                      />
                    </div>
                    <div className={styles.cardBody}>
                      <span className={styles.cardTitle}>{p.name}</span>
                      <span className={styles.cardSub}>{cardSub(p)}</span>
                      {cardChips(p).length > 0 ? (
                        <span className={styles.cardTags}>
                          {cardChips(p).map((value) => (
                            <span key={value} className={browseStyles.tag} data-curio-tag-chip="true">
                              {value}
                            </span>
                          ))}
                        </span>
                      ) : null}
                    </div>
                    <div className={styles.cardThumbnail}>
                      <DataflowThumbnail preview={p.graph_preview} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </main>

        <CatalogBrowseDrawerShell presented={selected !== null} onLayoutChange={setDrawerSlotOpen}>
          {selected && (
            <CatalogBrowseDrawerBody
              kind="dataflow"
              headerTitle="Dataflow details"
              onClose={() => setSelectedId(null)}
              hero={
                <div className={`${browseStyles.drawerKindHero} ${browseStyles.drawerPreviewHero}`}>
                  <DataflowThumbnail preview={selected.graph_preview} />
                </div>
              }
              title={selected.name}
              badges={
                <>
                  {selected.kept_for_visit ? <KeptForTheVisit className={browseStyles.drawerCategoryBadge} /> : null}
                  <span className={browseStyles.drawerCategoryBadge}>{isCurios(selected) ? "By Curio" : "Yours"}</span>
                  {isCurios(selected) ? null : (
                    <span className={browseStyles.drawerCategoryBadge}>
                      Rev {selected.spec_revision}
                    </span>
                  )}
                </>
              }
              subtitle={selected.slug}
              metaLeft={
                countLabel(nodeCount(selected), "node") +
                " · " +
                countLabel(edgeCount(selected), "connection")
              }
              metaRight={catalogRelativeTime(selected.updated_at)}
              fresh={catalogIsFresh(selected.updated_at)}
              description={
                isCurios(selected)
                  ? joined(selected.description || undefined, HOW_TO_KEEP_A_CHANGE)
                  : selected.description
              }
              infoLabel="Dataflow info"
              infoRows={[
                ...categoryInfoRows(selected),
                ...(isCurios(selected)
                  ? []
                  : [
                      { label: "Revision", value: selected.spec_revision },
                      { label: "Last opened", value: catalogRelativeTime(selected.last_opened_at) },
                    ]),
                { label: "Updated", value: formatDate(selected.updated_at) },
                { label: "Created", value: formatDate(selected.created_at) },
              ]}
              tags={facetValues(selected.categories, "tags")}
              primaryAction={
                <button
                  type="button"
                  className={browseStyles.addToPaletteBtn}
                  onClick={() => openProject(selected.id)}
                >
                  Open dataflow
                </button>
              }
              secondaryAction={
                // Rendered from ``projectActions`` — the same list the context
                // menu below uses, so the two surfaces cannot disagree about
                // what may be done to a project again (#221). "Open" is the
                // primary action above, so it is dropped here.
                <div className={styles.detailButtonRow}>
                  {projectActions({ ownedByCurio: isCurios(selected), keptForVisit: selected.kept_for_visit })
                    .filter((action) => action.id !== "open")
                    .map((action) => (
                      <button
                        key={action.id}
                        className={
                          action.destructive
                            ? joined(styles.secondaryButton, styles.dangerButton)
                            : styles.secondaryButton
                        }
                        type="button"
                        disabled={busyId === selected.id}
                        onClick={() => runProjectAction(action.id, selected)}
                      >
                        {action.label}
                      </button>
                    ))}
                </div>
              }
            />
          )}
        </CatalogBrowseDrawerShell>
      </div>

      {contextMenu && (
        /* The same list the detail drawer renders. Both used to hardcode their
           own, and disagreed about what a project allowed (#221). The menu
           itself is shared with the three catalog grids, which had no menu at
           all until #285. */
        <CardContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          ariaLabel="Dataflow actions"
          items={projectActions({
            ownedByCurio: isCurios(contextMenu.project),
            keptForVisit: contextMenu.project.kept_for_visit,
          })}
          onSelect={(id) =>
            runProjectAction(id as ProjectActionId, contextMenu.project)
          }
          onDismiss={() => setContextMenu(null)}
        />
      )}
      {renameTarget ? (
        <PromptDialog
          title="Rename dataflow"
          fieldLabel="Name"
          initialValue={renameTarget.name}
          confirmLabel="Rename"
          onCancel={() => setRenameTarget(null)}
          onConfirm={(name) => {
            const project = renameTarget;
            setRenameTarget(null);
            void performRename(project, name);
          }}
        />
      ) : null}

      {categoriesTarget ? (
        <DataflowCategoriesDialog
          dataflowName={categoriesTarget.name}
          categories={categoriesTarget.categories}
          suggestionItems={projects}
          busy={busyId === categoriesTarget.id}
          onCancel={() => setCategoriesTarget(null)}
          onConfirm={(hand) => {
            const project = categoriesTarget;
            setCategoriesTarget(null);
            void performCategories(project, hand);
          }}
        />
      ) : null}

      {deleteTarget ? (
        <ConfirmDialog
          title={`Permanently delete "${deleteTarget.name}"?`}
          // DEC-057 3.4b: state the live-store scope + the operator's declared
          // backup posture - never claim irreversibility the platform can't
          // control.
          body={permanentDeletionNotice()}
          confirmLabel="Delete"
          destructive
          onCancel={() => setDeleteTarget(null)}
          onConfirm={() => {
            const project = deleteTarget;
            setDeleteTarget(null);
            void performDelete(project);
          }}
        />
      ) : null}

      <VersionBadge />
    </div>
  );
};

export default ProjectsList;
