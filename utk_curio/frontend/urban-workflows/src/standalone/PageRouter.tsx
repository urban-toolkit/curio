/**
 * The page's router.
 *
 * A page served with a dashboard's data is that dashboard for as long as it is
 * open: its rows, its packages and who is looking all come from that data
 * (`getEmbeddedDashboard`), and every part that asks `isStandaloneDashboard`
 * goes by it. So nothing else opens in it. Open dataflow, the logo and Sign out
 * load the address they go to, as a plain link does, and the page that comes
 * asks the server for what it shows. So does the dashboard when Back leads to
 * it: the server keeps it out of the browser's cache (`cli/static_server.py`),
 * and a page the browser brings back from its memory loads again.
 *
 * A hosted guest's own dashboard also loads again when the guest comes back to
 * it and the guest's sign-in is over (`signInElsewhere.ts`).
 *
 * Any other page moves in place, once the part of the app it goes to is here
 * (`pages/pageParts.tsx`).
 */
import React, { useEffect, useRef, useState } from "react";
import {
  Router,
  UNSAFE_createBrowserHistory as createBrowserHistory,
  createPath,
  parsePath,
  unstable_HistoryRouter as HistoryRouter,
} from "react-router-dom";
import type { To } from "react-router-dom";

import { loadPageAt, openWhole } from "../pages/pageParts";
import { letPageClose } from "../providers/flow/useSaveState";
import { basePath } from "../utils/basePath";
import { loadPage } from "../utils/pageLoad";
import { isStandaloneDashboard } from "./dashboardPayload";
import { loadAgain, watchTheGuestsSignIn } from "./signInElsewhere";

interface PageRouterProps {
  children: React.ReactNode;
}

/** *to* as the browser reads it: the router has put the base path on it. */
const createHref = (to: To): string => (typeof to === "string" ? to : createPath(to));

/** The router of a page that stays the dashboard it was served as. */
function ServedDashboardRouter({ basename, children }: PageRouterProps & { basename?: string }) {
  /** Whether one of the page's own ways out has closed it. */
  const left = useRef(false);
  const [byPageLoads] = useState(() => {
    const leaveFor = (to: To, replace: boolean): void => {
      left.current = true;
      // As a move in place, this one asks about an unsaved layout in the
      // page's own dialog alone, before it comes here.
      letPageClose();
      loadPage(createHref(to), replace);
    };
    return {
      createHref,
      go: (delta: number): void => window.history.go(delta),
      push: (to: To): void => leaveFor(to, false),
      replace: (to: To): void => leaveFor(to, true),
    };
  });

  useEffect(() => {
    const dashboard = window.location.pathname;
    // Brought back from the browser's memory, the page is as it was left. What
    // it went on to can have changed the dataflow since, or signed a visitor in.
    const onPageShow = (event: PageTransitionEvent): void => {
      if (event.persisted && left.current) loadAgain();
    };
    // A reload of a dashboard that had opened in place shares its history with
    // the page before it, so Back changes the address alone.
    const onPopState = (): void => {
      if (window.location.pathname !== dashboard) loadAgain();
    };
    window.addEventListener("pageshow", onPageShow);
    window.addEventListener("popstate", onPopState);
    return () => {
      window.removeEventListener("pageshow", onPageShow);
      window.removeEventListener("popstate", onPopState);
    };
  }, []);
  useEffect(watchTheGuestsSignIn, []);

  return (
    <Router basename={basename} location={window.location} navigator={byPageLoads}>
      {children}
    </Router>
  );
}

/**
 * The browser's history, where a move to a page whose part is still to come
 * waits for it. The page and its address then change together, as they do at
 * once for a page that is here: meanwhile the page left behind goes on under
 * its own address, by which its requests name their dataflow
 * (`utils/requestHeaders.ts`). Of several moves, the last one is made. A part
 * that is gone opens the page whole, once; after that the page says so.
 */
function historyOfPages() {
  const history = createBrowserHistory({ v5Compat: true });
  let moves = 0;
  const move = (replace: boolean) => (to: To, state?: unknown): void => {
    const go = () => (replace ? history.replace(to, state) : history.push(to, state));
    const { pathname } = typeof to === "string" ? parsePath(to) : to;
    // A change of the page's own address, such as its query, is no move.
    if (!pathname || pathname === window.location.pathname) return go();
    moves += 1;
    const asked = moves;
    const coming = loadPageAt(pathname);
    if (!coming) return go();
    coming.then(
      () => {
        if (asked === moves) go();
      },
      () => {
        if (asked === moves && !openWhole(createHref(to), replace)) go();
      },
    );
  };
  return Object.assign(Object.create(history) as typeof history, {
    push: move(false),
    replace: move(true),
    listen: (listener: Parameters<typeof history.listen>[0]) =>
      history.listen((update) => {
        // Back or Forward, in place of a move that still waits.
        if (update.action === "POP") moves += 1;
        listener(update);
      }),
  });
}

/** The router of any other page. */
function PagesRouter({ basename, children }: PageRouterProps & { basename?: string }) {
  const [history] = useState(historyOfPages);
  return (
    <HistoryRouter basename={basename} history={history}>
      {children}
    </HistoryRouter>
  );
}

export function PageRouter({ children }: PageRouterProps) {
  const basename = basePath() || undefined;
  return isStandaloneDashboard() ? (
    <ServedDashboardRouter basename={basename}>{children}</ServedDashboardRouter>
  ) : (
    <PagesRouter basename={basename}>{children}</PagesRouter>
  );
}
