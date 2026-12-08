import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faFileImport, faGear } from "@fortawesome/free-solid-svg-icons";
import {
  matchesAgentSearch,
  sortAgentCards,
  installLabel,
  installTitle,
  type AgentCard,
} from "../../../services/agents";

import { requestAgentModel } from "../../apiSettings/apiSettingsRequest";
import { AgentImportModal } from "./AgentImportModal";
import { AgentDetailModal } from "./AgentDetailModal";
import { PackageSearchRow } from "../../packages/publishing/PackageSearchRow";
import { DrawerHeader } from "../../packages/publishing/DrawerHeader";
import footerStyles from "../../packages/publishing/DrawerFooter.module.css";
import shell from "../../packages/publishing/CatalogDrawerShell.module.css";
import { useDrawerDragThrough } from "../../packages/publishing/useDrawerDragThrough";
import { pinnedDrawer } from "../../packages/publishing/pinnedDrawer";
import { SortMode } from "../../../services/packages";
import {
  agentCategoryIcon,
  agentCategoryKey,
} from "../../menus/nodes/agentsPalette/agentCategoryStyle";
import tabStyles from "../../packages/publishing/DrawerTabs.module.css";
import cardStyles from "../../packages/publishing/PackageCard.module.css";
import styles from "./AgentCatalogDrawer.module.css";
import { AgentScope, useAgentCatalogDrawer } from "./useAgentCatalogDrawer";
import ConfirmDialog from "../../ConfirmDialog";
import { answerEscape, escapeAnswered, isTopDrawer } from "../../ModalShell";

export interface AgentCatalogDrawerProps {
  /** When true, the scrim fades in and the panel slides in from the right
   * (memo dev/43 — the same two-phase presentation as the Nodes/Datasets
   * drawers). The drawer stays mounted while false during the exit slide. */
  presented: boolean;
  projectId: string | null;
  /** Creates and saves the dataflow on first use; see useAgentCatalogDrawer. */
  onEnsureProject?: () => Promise<string | null>;
  /** Pinned keeps the drawer open (backdrop/Escape won't dismiss it). */
  pinned: boolean;
  onPinToggle: () => void;
  /** Scrim-click and Escape dismissal (gated by the pin). */
  onRequestClose?: () => void;
  /** Called once the exit transition finishes (the owner unmounts then). */
  onExitComplete?: () => void;
}

// Slot names come from the shared vocabulary (datasetCatalogDrawerTypes'
// TAB_LABEL): "Browse all" and "In project" mean the same thing in every
// catalog, and the third is this kind's own.
//
// No "featured" slot: both peers declare one, but the Node drawer maps it onto
// "Browse all" as a dead member, and agents have nothing to feature. A tab
// that renders the same rows under a second name is worse than three honest
// ones.
const SCOPES: { key: AgentScope; label: string }[] = [
  { key: "browse", label: "Browse all" },
  { key: "installed", label: "In project" },
];

const SUBTITLE: Record<AgentScope, string> = {
  browse: "Agents available in this project.",
  installed: "Agents added to this project.",
};

/**
 * Two-scope Agent Catalog drawer (the Agents Roster): Browse all, In project.
 * Reuses the shared catalog chrome — DrawerTabs tab styling, PackageSearchRow
 * (search + sort), and the PackageCard row grid with a category-tinted avatar —
 * so agents match the Data / Node catalog drawers (dev/68). Data + lifecycle
 * live in ``useAgentCatalogDrawer``.
 *
 * It no longer carries a publish control: publishing is a decision about an
 * agent rather than about this dataflow, so it lives on the Agent Catalog
 * page's detail drawer, which is the surface that has no project.
 *
 * Per DEC-042 (dev/21) the static dark roster header carries the **Pin button
 * only** — no Close, no agent identity, no agent-cycling controls. Dismissal is
 * the backdrop/Escape (gated by the pin); the opened agent view has its own
 * identity header (AgentChatPanel).
 */
export const AgentCatalogDrawer: React.FC<AgentCatalogDrawerProps> = ({
  presented,
  projectId,
  onEnsureProject,
  pinned,
  onPinToggle,
  onRequestClose,
  onExitComplete,
}) => {
  const c = useAgentCatalogDrawer(presented, projectId, onEnsureProject);
  const panelRef = useRef<HTMLElement>(null);
  const dragThrough = useDrawerDragThrough();
  const pin = pinnedDrawer(pinned);
  // Upload-import (dev/36), opened from the footer's Import package button.
  const [importOpen, setImportOpen] = useState(false);
  const [detailCard, setDetailCard] = useState<AgentCard | null>(null);
  // Search/sort are pure view state over the hook's per-scope cache (dev/68) —
  // client-side like the Node Catalog drawer, persisting across scope tabs.
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<SortMode>("new");
  // Add and Remove both confirm here (#196, #197). AgentRow is a child, so the
  // pending card lives in the drawer rather than in the row that opened it.
  const [confirmAction, setConfirmAction] = useState<{
    title: string;
    body: React.ReactNode;
    confirmLabel: string;
    destructive: boolean;
    run: () => Promise<void>;
  } | null>(null);

  const requestUninstall = useCallback(
    (card: AgentCard) => {
      setConfirmAction({
        title: `Remove ${card.name} from this project?`,
        confirmLabel: "Remove",
        destructive: true,
        // No lead line repeating the title: the dialog already asks
        // "Remove <name> from this project?" above this, and printing it twice
        // pushes the one sentence a reader needs down the box.
        body:
          `The agent stays in your account and in your other projects. Add it ` +
          `back here any time.`,
        run: () => c.uninstall(card),
      });
    },
    [c],
  );

  const requestInstall = useCallback(
    (card: AgentCard) => {
      const requires = card.requiresAgents ?? [];
      setConfirmAction({
        title: `Add ${card.name}?`,
        confirmLabel: "Add to project",
        destructive: false,
        body: (
          <>
            <p>
              Add {card.name} ({card.dirName}) to this project?
            </p>
            {/* dev/106: the same hard dependencies the card lists, restated
                here so they are disclosed before the click commits. */}
            {requires.length ? (
              <>
                <p>It requires:</p>
                <ul>
                  {requires.map((r) => (
                    <li key={r.id}>
                      {r.name}
                      {r.installedInProject
                        ? " (already in this project)"
                        : r.visible
                          ? " (not installed)"
                          : " (unavailable)"}
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
          </>
        ),
        run: () => c.install(card),
      });
    },
    [c],
  );

  const visibleCards = useMemo(
    () => sortAgentCards(c.cards.filter((card) => matchesAgentSearch(card, search)), sort),
    [c.cards, search, sort],
  );

  useEffect(() => {
    if (!presented) return;
    panelRef.current?.focus();
  }, [presented]);

  useEffect(() => {
    if (!presented) return;
    const onKey = (e: KeyboardEvent) => {
      // A modal rendered inside this drawer (API Settings, agent import), or
      // a drawer opened over it, owns Escape while it is open, the one it
      // closed on included. This listener was registered first, so the modal
      // cannot stop it from firing - it has to stand down itself.
      if (escapeAnswered(e)) return;
      if (!isTopDrawer(panelRef.current)) return;
      if (e.key === "Escape" && !pinned) {
        answerEscape(e);
        onRequestClose?.();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [presented, pinned, onRequestClose]);

  // The exit slide reports completion from the panel's own transform
  // transition (memo dev/43); the owner's timer is the fallback.
  const handlePanelTransitionEnd = useCallback(
    (e: React.TransitionEvent<HTMLElement>) => {
      if (e.target !== panelRef.current || e.propertyName !== "transform" || presented) return;
      onExitComplete?.();
    },
    [onExitComplete, presented],
  );

  return (
    <div
      className={`${shell.overlayRoot} ${styles.overlayRoot} ${
        presented ? shell.overlayRootPresented : ""
      }`}
      data-curio-agent-catalog-drawer="true"
      aria-hidden={!presented}
      {...dragThrough}
      {...pin.root}
    >
      {/* The scrim's label is deliberately NOT the header close button's. The
          Node drawer gives both the same accessible name, which makes an
          unscoped get_by_role lookup ambiguous - its own e2e has to resolve
          the dialog by heading to work around it. */}
      <button
        type="button"
        className={shell.scrim}
        aria-label="Dismiss Agent Catalog"
        onClick={() => {
          if (!pinned) onRequestClose?.();
        }}
      />
      <aside
        ref={panelRef}
        className={shell.drawer}
        role="dialog"
        {...pin.panel}
        aria-labelledby="agent-catalog-drawer-title"
        tabIndex={-1}
        data-curio-open-drawer={presented || undefined}
        onTransitionEnd={handlePanelTransitionEnd}
      >
      <DrawerHeader
        kind="agent"
        title="Agent Catalog"
        titleId="agent-catalog-drawer-title"
        subtitle={SUBTITLE[c.scope]}
        closeAriaLabel="Close Agent Catalog drawer"
        pinned={pinned}
        onPinToggle={onPinToggle}
        onClose={() => onRequestClose?.()}
        actions={
          // The model each agent runs on lives in API Settings' Agent
          // configuration tab, which opens over this drawer.
          <button
            type="button"
            className={styles.headerSettingsBtn}
            aria-haspopup="dialog"
            onClick={() => requestAgentModel()}
          >
            <FontAwesomeIcon icon={faGear} aria-hidden /> API Settings
          </button>
        }
      />

      {/* Shared catalog search/sort bar (dev/68) — the same component, order
          and geometry as the Data/Node catalog drawers, per the concept. */}
      <PackageSearchRow
        search={search}
        sort={sort}
        onSearchChange={setSearch}
        onSortChange={setSort}
        placeholder="Search agents, publishers, tags…"
        sortAriaLabel="Sort agents"
      />

      <nav className={tabStyles.tabs} aria-label="Agent catalog scopes">
        {SCOPES.map((s) => (
          <button
            key={s.key}
            type="button"
            className={`${tabStyles.tab} ${c.scope === s.key ? tabStyles.tabActive : ""}`}
            aria-pressed={c.scope === s.key}
            onClick={() => c.setScope(s.key)}
          >
            {s.label}
            {/* The same badge the Data and Node drawers put on this tab. This
                one had none, so the three drawers reported the dataflow's
                contents in two different ways. */}
            {s.key === "installed" && c.installedCount > 0 ? (
              <span className={`${tabStyles.tabBadge} ${tabStyles.tabBadgeDark}`}>
                {c.installedCount}
              </span>
            ) : null}
          </button>
        ))}
      </nav>

      <div className={shell.scrollBody}>
        {c.error ? (
          <div className={shell.error} role="alert">
            {c.error}
          </div>
        ) : null}

        {c.loading ? (
          <div className={shell.empty}>Loading agents…</div>
        ) : visibleCards.length === 0 ? (
          <div className={shell.empty}>
            {c.cards.length > 0
              ? "No agents match the current filters."
              : c.scope === "installed"
                ? "No agents added to this project yet."
                : "No agents match the current filters."}
          </div>
        ) : (
          <div className={shell.cardList}>
            {visibleCards.map((card) => (
              <AgentRow
                key={card.dirName}
                card={card}
                state={c}
                hasProject={!!projectId}
                onRequestInstall={requestInstall}
                onRequestUninstall={requestUninstall}
                onOpenDetails={setDetailCard}
              />
            ))}
          </div>
        )}
      </div>

      {/* The card's "View details". The modal already existed and the browse
          page used it; the canvas drawer never opened it, so from the canvas an
          agent's capabilities and prompts were unreadable. */}
      {detailCard ? (
        <AgentDetailModal agent={detailCard} onClose={() => setDetailCard(null)} />
      ) : null}

      {/* The shared footer's geometry, but its own control: DrawerFooter wraps
          a single-archive file input, and an agent import is a manifest plus
          its prompt files, picked inside AgentImportModal. Reusing the styles
          keeps this footer identical to the other two drawers; reusing the
          component would have meant shipping the wrong picker. */}
      <footer className={footerStyles.footer}>
        <button
          type="button"
          className={footerStyles.footerPrimary}
          aria-haspopup="dialog"
          onClick={() => setImportOpen(true)}
        >
          {/* The same glyph `DrawerFooter` renders for its two callers. This
              footer reuses that stylesheet but not the component, so it has to
              say so itself. */}
          <FontAwesomeIcon icon={faFileImport} aria-hidden /> Import agent
        </button>
      </footer>

      {importOpen ? (
        <AgentImportModal
          onClose={() => setImportOpen(false)}
          onImported={() => {
            setImportOpen(false);
            // There is no "My imports" tab to send the user to any more. The
            // uploaded definition is an account-level thing and shows up under
            // "Browse all" like every other agent this account can reach.
            c.setScope("browse");
            void c.reload();
          }}
        />
      ) : null}
      {confirmAction ? (
        <ConfirmDialog
          title={confirmAction.title}
          body={confirmAction.body}
          confirmLabel={confirmAction.confirmLabel}
          destructive={confirmAction.destructive}
          // Opened from inside the drawer, which paints above the default
          // modal layer - without this the confirm button is under it.
          layer="overlay"
          onCancel={() => setConfirmAction(null)}
          onConfirm={() => {
            const { run } = confirmAction;
            setConfirmAction(null);
            void run();
          }}
        />
      ) : null}
      </aside>
    </div>
  );
};

const AgentRow: React.FC<{
  card: AgentCard;
  state: ReturnType<typeof useAgentCatalogDrawer>;
  hasProject: boolean;
  onRequestInstall: (card: AgentCard) => void;
  onRequestUninstall: (card: AgentCard) => void;
  onOpenDetails: (card: AgentCard) => void;
}> = ({
  card, state, hasProject,
  onRequestInstall, onRequestUninstall, onOpenDetails,
}) => {
  const busy = state.busyCoord === card.dirName;
  /** In the dataflow this drawer is open on.
   *
   *  `installedInProject` alone is false for EVERYTHING until the dataflow is
   *  saved, because it is derived from the project lockfile and there is no
   *  project yet. An agent already in the account is in this dataflow one save
   *  away - `save_project` seeds them - so counting it here is what stops the
   *  same agent appearing under "In project" and, simultaneously, under
   *  "Browse all" offering to add it. */
  const inThisDataflow =
    card.installedInProject === true || (!hasProject && card.imported === true);
  // The shared catalog card grid: 72px avatar | body | action. There is no
  // accent stripe - it was dropped from every catalog card because the
  // avatar tint already carries the category, and PackageCard.module.css no
  // longer defines .cardAccent, so the div was rendering unstyled into the
  // grid's first column and displacing the avatar.
  const categoryKey = agentCategoryKey(card.category);
  const avatarClass = styles[`avatar_${categoryKey}` as keyof typeof styles] ?? "";
  return (
    // The cross-surface identity attribute: this card, its row in the tools
    // palette and its card on /catalog/agents all carry the same coordinate,
    // which is what lets an install be asserted end to end without reading a
    // hashed CSS class. data-pkg-dir and data-dataset-id do the same job.
    <article className={`${cardStyles.card} ${styles.agentCard}`} data-agent-coord={card.dirName}>
      {/* The square, and the way into the agent's details beneath it - the same
          position on every drawer card. */}
      <div className={cardStyles.cardAvatarCol}>
        <button
          type="button"
          className={`${cardStyles.cardAvatar} ${cardStyles.cardAvatarButton} ${avatarClass}`}
          /* Short, and to its right: clear of the tabs above the list and of
             the card's button. The name is in its accessible name. */
          data-tooltip="View details"
          data-tooltip-side="right"
          aria-label={`View ${card.name} details`}
          onClick={() => onOpenDetails(card)}
        >
          <FontAwesomeIcon
            icon={agentCategoryIcon(card.category)}
            className={styles.avatarIcon}
            aria-hidden
          />
        </button>
        <button
          type="button"
          className={cardStyles.avatarDetailsLink}
          onClick={() => onOpenDetails(card)}
        >
          View details
        </button>
      </div>

      <div className={cardStyles.cardBody}>
        <h3 className={cardStyles.cardTitle}>{card.name}</h3>
        <div className={cardStyles.cardMetaRow}>
          <span className={cardStyles.cardMetaText}>
            {card.purpose || card.capabilities.join(" · ")}
          </span>
        </div>
        <div className={cardStyles.tagRow}>
          <span className={cardStyles.tag}>{card.category}</span>
          {card.hooks.map((h) => (
            <span key={h} className={cardStyles.tag}>hook: {h}</span>
          ))}
          <span className={cardStyles.versionBadge}>v{card.version.split(".")[0]}</span>
        </div>
        {/* dev/106: hard dependencies, disclosed before the click. */}
        {(card.requiresAgents ?? []).length ? (
          <div className={styles.requiresLine}>
            Requires:{" "}
            {(card.requiresAgents ?? []).map((r, i) => (
              <span key={r.id}>
                {i ? ", " : ""}
                <span className={r.installedInProject ? styles.requireMet : styles.requireMissing}>
                  {r.name}
                  {r.installedInProject ? " ✓" : r.visible ? " (not installed)" : " (unavailable)"}
                </span>
              </span>
            ))}
          </div>
        ) : null}
      </div>

      <div className={cardStyles.cardAction}>
        {/* One control, and which one is decided by `inThisDataflow`: in, so
            Remove; not in, so Add. Never both, and never Add for something the
            dataflow already has.

            That last case was the bug. Before the first save a dataflow has no
            project, so `installedInProject` is false for EVERYTHING - and an
            agent already in the account appeared under "In project" while
            simultaneously appearing under "Browse all" offering to add it. The
            same agent, twice, saying two different things. `inThisDataflow`
            counts an account agent as present, because `save_project` seeds
            the account's agents into the dataflow the moment it exists.

            There is no per-agent settings cog. Curio no longer offers a surface
            for capping runs or spend, so the three policy scopes it used to
            open have nothing left to edit. */}
        {inThisDataflow ? (
          <button
            type="button"
            className={`${cardStyles.btnSecondary} ${styles.secondaryBtn}`}
            /* Not gated on `hasProject`. An agent already in the account takes
               this branch even before the first save, so gating here left the
               card showing a disabled control and nothing else - the same dead
               end #190 and #199 report, reached through the other branch. The
               handler already creates the dataflow on the click (`uninstall` ->
               `resolveProjectId`), exactly as Add does; only this attribute
               still said otherwise. */
            disabled={busy}
            data-tooltip={
              hasProject
                ? `Remove ${card.name} from this project`
                : `Remove ${card.name}; this saves the dataflow first`
            }
            onClick={() => onRequestUninstall(card)}
          >
            Remove from project
          </button>
        ) : (
          <button
            type="button"
            className={`${cardStyles.btnInstall} ${styles.installBtn}`}
            disabled={busy}
            data-tooltip={installTitle(card)}
            onClick={() => onRequestInstall(card)}
          >
            {installLabel(card)}
          </button>
        )}

        {/* No publish, unpublish, or all-projects control on a card.
            Those are account-level decisions about one agent, and they live in
            the Agent Catalog page's detail drawer with the rest of them - a
            card here offers the per-PROJECT action and a way in, nothing more.
            The card previously carried four of them at once: the publish pill,
            an Unpublish, "Remove from all projects" and "Add to all projects". */}
      </div>
    </article>
  );
};
