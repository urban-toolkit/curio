/**
 * Each page's own part of the app: files of its own, which load when the page
 * is asked for. What every page needs is in the main script (`index.tsx`).
 *
 * As the app opens, the part of its address loads beside the sign-in check,
 * under the spinner that check shows. From then on the page you leave stays
 * until the page you go to is here (`standalone/PageRouter.tsx`), so no page
 * is ever shown without its part.
 *
 * A deploy replaces the files. A tab left open across one asks for a part that
 * is gone: the browser then opens the address whole, once, and the page that
 * comes names the files there are now.
 */
import React, { useEffect, useState } from "react";
import { Navigate, matchRoutes, type RouteObject } from "react-router-dom";

import { Loading } from "../components/login/Loading";
import { letPageClose } from "../providers/flow/useSaveState";
import { basePath } from "../utils/basePath";
import { loadPage, reloadPage } from "../utils/pageLoad";

/** Session storage: the build a part was lost in when the tab last opened an address whole. */
const OPENED_WHOLE = "curio.openedWhole";

/** The build this page is of: its first script, which lists every part's files
 *  and so has another name in a build that changes any. */
const thisBuild = (): string => document.querySelector<HTMLScriptElement>("script[src]")?.src ?? "";

interface Part {
  /** Whether its files are here. */
  here: () => boolean;
  load: () => Promise<unknown>;
}

/** The part behind each component `pagePart` made. */
const parts = new Map<unknown, Part>();

/**
 * Opens *href* whole, as a plain link does, or with none the tab's own address,
 * in place of a page or a window whose part did not load. Once for each build:
 * when the page that comes is of the same one, its part is gone for good, and
 * it says so. That other parts of it load tells nothing of this one, so no part
 * that loads clears the note. Returns whether it opens.
 */
export function openWhole(href?: string, replace = false): boolean {
  try {
    const build = thisBuild();
    if (window.sessionStorage.getItem(OPENED_WHOLE) === build) return false;
    window.sessionStorage.setItem(OPENED_WHOLE, build);
  } catch {
    // A browser that keeps nothing cannot say it was done once.
    return false;
  }
  // What the page asks about unsaved work, it asked before the move.
  letPageClose();
  if (href === undefined) reloadPage();
  else loadPage(href, replace);
  return true;
}

/** In place of what did not load, when opening the address whole did not help. */
const NotLoaded: React.FC = () => (
  <div role="alert" className="alert alert-danger position-fixed top-50 start-50 translate-middle">
    <p>This page did not load. Check your connection, then try again.</p>
    <button type="button" className="btn btn-outline-danger btn-sm" onClick={reloadPage}>
      Try again
    </button>
  </div>
);

/**
 * The component in the part *ask* imports, as its default export. It shows at
 * once when the part is here, and its `ahead` loads the part before anything
 * shows it, in silence: a part that does not load then is asked for again when
 * it is needed.
 */
export function pagePart<P extends object = object>(
  ask: () => Promise<{ default: React.ComponentType<P> }>,
): React.FC<P> & { ahead: () => Promise<void> } {
  let shown: React.ComponentType<P> | null = null;
  let waited: React.ComponentType<P> | null = null;
  const load = async (): Promise<React.ComponentType<P>> => {
    shown ??= (await ask()).default;
    return shown;
  };
  const needed = async (): Promise<{ default: React.ComponentType<P> }> => {
    try {
      return { default: await load() };
    } catch (error) {
      console.error("[pages] a page's part did not load:", error);
      // Never settled, so nothing shows until the page that comes takes over.
      return openWhole() ? new Promise(() => undefined) : { default: NotLoaded };
    }
  };
  function PagePart(props: P) {
    // The page itself when its part is here: `React.lazy` shows the fallback
    // first even then. One `React.lazy` for all who wait: a page that waits is
    // begun anew each time React tries it, and would ask anew each time.
    const [Page] = useState<React.ComponentType<P>>(
      () => shown ?? (waited ??= React.lazy(needed) as unknown as React.ComponentType<P>),
    );
    // Once the page is left, so that the next one to show it asks again for a
    // part that did not load.
    useEffect(
      () => () => {
        waited = null;
      },
      [],
    );
    return <Page {...props} />;
  }
  parts.set(PagePart, { here: () => shown !== null, load });
  return Object.assign(PagePart, { ahead: () => load().then(() => undefined, () => undefined) });
}

let routes: RouteObject[] = [];

/** The app's routes: their elements say which page, of which part, is at which address. */
export function setPageRoutes(all: RouteObject[]): void {
  routes = all;
}

function partsIn(element: React.ReactNode): Part[] {
  return React.Children.toArray(element).flatMap((child) => {
    if (!React.isValidElement<{ children?: React.ReactNode }>(child)) return [];
    const part = parts.get(child.type);
    return [...(part ? [part] : []), ...partsIn(child.props.children)];
  });
}

/** What is still to come of the page at *pathname*, an address with the app's
 *  base path: its part, and the part of the frame around it. A route that only
 *  goes on to another says which (`handle.leadsTo`), and has that one's. */
function missingAt(pathname: string): Part[] {
  return (matchRoutes(routes, pathname, basePath() || "/") ?? [])
    .flatMap(({ route }) => {
      const leadsTo = (route.handle as { leadsTo?: string } | undefined)?.leadsTo;
      return [...partsIn(route.element), ...(leadsTo ? missingAt(basePath() + leadsTo) : [])];
    })
    .filter((part) => !part.here());
}

/** Loads what is missing of the page at *pathname*, and rejects when some of it
 *  does not load. Null when the page is all here. */
export function loadPageAt(pathname: string): Promise<void> | null {
  const missing = missingAt(pathname);
  return missing.length > 0 ? Promise.all(missing.map((part) => part.load())).then(() => undefined) : null;
}

/** A page that does not load ahead of its turn is asked for again when it comes. */
const inSilence = (loading: Promise<void> | null): Promise<void> =>
  Promise.resolve(loading ?? undefined).catch(() => undefined);

/** Loads the page at the route *path* before anybody goes there. Never rejects. */
export const loadAhead = (path: string): Promise<void> => inSilence(loadPageAt(basePath() + path));

/** Loads the page at the tab's own address, which the app is about to show. Never rejects. */
export const loadOpeningPage = (): Promise<void> => inSilence(loadPageAt(window.location.pathname));

/** Loads what a sign-in leads to: the page at the address, behind the form, and
 *  the route *entry*, which the form goes on to. Never rejects. */
export const loadPagesBehindSignIn = (entry: string): Promise<unknown> =>
  Promise.all([loadOpeningPage(), loadAhead(entry)]);

/** Goes on to the route *to*, in this page's place. While that page's part is
 *  still to come it shows the spinner, not an empty page. */
export const Redirect: React.FC<{ to: string }> = ({ to }) => {
  const [waits] = useState(() => missingAt(basePath() + to).length > 0);
  return (
    <>
      {waits ? <Loading /> : null}
      <Navigate to={to} replace />
    </>
  );
};
