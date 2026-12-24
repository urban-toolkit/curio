/**
 * The page's router.
 *
 * A page served with a dashboard's data is that dashboard for as long as it is
 * open: its rows, its packages and who is looking all come from that data
 * (`getEmbeddedDashboard`), and every part that asks `isStandaloneDashboard`
 * goes by it. So nothing else opens in it. Open dataflow, the logo and Sign out
 * load the address they go to, as a plain link does, and the page that comes
 * asks the server for what it shows.
 *
 * Any other page moves in place.
 */
import React from "react";
import { BrowserRouter, Router, createPath } from "react-router-dom";
import type { To } from "react-router-dom";

import { basePath } from "../utils/basePath";
import { loadPage } from "../utils/pageLoad";
import { isStandaloneDashboard } from "./dashboardPayload";

/** *to* as the browser reads it: the router has put the base path on it. */
const createHref = (to: To): string => (typeof to === "string" ? to : createPath(to));

const askNothing = (event: Event): void => event.stopImmediatePropagation();

function leaveFor(to: To, replace: boolean): void {
  // What a move asks about an unsaved layout, the page asks before it, in its
  // own dialog (`useLeaveGuard`). The browser asks nothing more as this load
  // closes the page (`useLeavePageGuard`), as it does of a move in place.
  window.addEventListener("beforeunload", askNothing, { capture: true, once: true });
  loadPage(createHref(to), replace);
}

const byPageLoads = {
  createHref,
  go: (delta: number): void => window.history.go(delta),
  push: (to: To): void => leaveFor(to, false),
  replace: (to: To): void => leaveFor(to, true),
};

export function PageRouter({ children }: { children: React.ReactNode }) {
  const basename = basePath() || undefined;
  if (!isStandaloneDashboard()) {
    return <BrowserRouter basename={basename}>{children}</BrowserRouter>;
  }
  return (
    <Router basename={basename} location={window.location} navigator={byPageLoads}>
      {children}
    </Router>
  );
}
