/**
 * Each page of the app is a part of its own, which loads when the page is asked
 * for (`pages/pageParts.tsx`). A part that is here shows at once. One that is
 * still to come leaves the spinner up, never an empty page.
 *
 * A deploy replaces the parts' files, so a tab open since before it can ask for
 * one that is gone. The browser then opens the address whole, once, and the
 * page that comes asks for the files there are now. If that page's part does
 * not load either, the page says so and offers another try.
 */
import React, { Suspense } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes, createRoutesFromElements, useLocation } from "react-router-dom";

/** Each address the tab opened whole, and whether the browser would have asked first about unsaved work. */
const mockOpened: { whole: string; asked: boolean }[] = [];

function mockClosingAsks(): boolean {
  const closing = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(closing);
  return closing.defaultPrevented;
}

// jsdom loads no page: this notes the load, and leaves the page open.
jest.mock("../../utils/pageLoad", () => ({
  loadPage: (href: string, replace = false) => mockOpened.push({ whole: `${href}${replace ? " in its place" : ""}`, asked: mockClosingAsks() }),
  reloadPage: () => mockOpened.push({ whole: "its own address", asked: mockClosingAsks() }),
}));

import { useLeavePageGuard } from "../../providers/flow/useSaveState";
import { Redirect, loadAhead, loadPageAt, loadPagesBehindSignIn, openWhole, pagePart, setPageRoutes } from "../../pages/pageParts";

/**
 * A page's part, which *arrives* or *fails*. As with `import()`, all who ask
 * share the download on its way and what came of it, and one that failed is
 * begun again: *asks* counts the downloads.
 */
function part(text: string) {
  type File = { default: React.FC };
  let asks = 0;
  let download: Promise<File> | null = null;
  let resolve!: (file: File) => void;
  let reject!: (error: Error) => void;
  const begin = () => {
    asks += 1;
    return new Promise<File>((good, bad) => {
      [resolve, reject] = [good, bad];
    });
  };
  const Page = pagePart(() => (download ??= begin()));
  return {
    Page,
    asks: () => asks,
    arrives: () => act(async () => resolve({ default: () => <p>{text}<Outlet /></p> })),
    fails: () =>
      act(async () => {
        reject(new Error("Loading chunk 42 failed"));
        download = null;
      }),
  };
}

const shown = () => document.body.textContent;
/** *page* as the app shows it, with *beside* it what is on the page already. */
const show = (page: React.ReactElement, beside?: React.ReactElement) =>
  render(<>{beside}<Suspense fallback={<p>waiting</p>}>{page}</Suspense></>, { wrapper: MemoryRouter });

/** The tab opened an address whole, and the page that came is of the same build. */
function openedWhole(): void {
  openWhole();
  mockOpened.length = 0;
}

let logged: jest.SpyInstance;
beforeEach(() => {
  mockOpened.length = 0;
  window.sessionStorage.clear();
  setPageRoutes([]);
  logged = jest.spyOn(console, "error").mockImplementation(() => undefined);
});
afterEach(() => {
  logged.mockRestore();
  jest.restoreAllMocks();
});

describe("a page's part", () => {
  it("shows once it is here, and at once from then on", async () => {
    const gallery = part("Your dataflows");
    const first = show(<gallery.Page />);
    expect(shown()).toBe("waiting");
    await gallery.arrives();
    expect(shown()).toBe("Your dataflows");
    first.unmount();

    show(<gallery.Page />);
    expect(shown()).toBe("Your dataflows");
    expect(gallery.asks()).toBe(1);
  });

  it("shows at once when it was loaded ahead", async () => {
    const canvas = part("The canvas");
    const ahead = canvas.Page.ahead();
    await canvas.arrives();
    await ahead;
    show(<canvas.Page />);
    expect(shown()).toBe("The canvas");
  });

  it("that did not load ahead is asked for again when it is needed, in silence until then", async () => {
    const canvas = part("The canvas");
    const ahead = canvas.Page.ahead();
    await canvas.fails();
    await expect(ahead).resolves.toBeUndefined();
    expect(mockOpened).toEqual([]);

    show(<canvas.Page />);
    await canvas.arrives();
    expect(shown()).toBe("The canvas");
  });
});

describe("a part that is gone", () => {
  /** Unsaved work the browser would ask about. */
  const Unsaved = () => {
    useLeavePageGuard(null, true);
    return null;
  };

  it("opens the address whole, and nothing takes the spinner's place until the page that comes does", async () => {
    const monitor = part("Monitor");
    show(<monitor.Page />, <Unsaved />);
    expect(mockClosingAsks()).toBe(true);
    await monitor.fails();
    // The page asked about unsaved work before the move, so the browser does not.
    expect(mockOpened).toEqual([{ whole: "its own address", asked: false }]);
    expect(shown()).toBe("waiting");
  });

  it("opens it once: a page opened whole whose part is gone too says so, and asks no more", async () => {
    openedWhole();
    const monitor = part("Monitor");
    show(<monitor.Page />);
    await monitor.fails();
    expect(screen.getByRole("alert")).toHaveTextContent("This page did not load. Check your connection, then try again.");
    expect(mockOpened).toEqual([]);
    // React begins a page that waits anew each time it tries it: were each a
    // download of its own, the page would ask for the part forever.
    expect(monitor.asks()).toBe(1);

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(mockOpened).toEqual([{ whole: "its own address", asked: false }]);
  });

  it("says so at once in a browser that keeps nothing, where once cannot be told from always", async () => {
    jest.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("denied");
    });
    const monitor = part("Monitor");
    show(<monitor.Page />);
    await monitor.fails();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(mockOpened).toEqual([]);
  });

  it("is asked for again by the next page that shows it", async () => {
    openedWhole();
    const monitor = part("Monitor");
    const first = show(<monitor.Page />);
    await monitor.fails();
    first.unmount();

    show(<monitor.Page />);
    expect(shown()).toBe("waiting");
    await monitor.arrives();
    expect(shown()).toBe("Monitor");
  });
});

describe("the page at an address", () => {
  /** The app's routes, small: a frame around two catalogs, and an address that goes on to one. */
  function app() {
    const frame = part("Catalogs: ");
    const nodes = part("Nodes");
    const data = part("Data");
    const Behind: React.FC<{ children: React.ReactNode }> = ({ children }) => <>{children}</>;
    const routes = (
      <>
        <Route path="/catalog" element={<Behind><frame.Page /></Behind>}>
          <Route path="nodes" element={<nodes.Page />} />
          <Route path="data/:id?" element={<data.Page />} />
        </Route>
        <Route path="/" handle={{ leadsTo: "/catalog/nodes" }} element={<Redirect to="/catalog/nodes" />} />
      </>
    );
    setPageRoutes(createRoutesFromElements(routes));
    return { frame, nodes, data, routes };
  }

  it("is its part and its frame's, asked for together, and nothing once both are here", async () => {
    const { frame, nodes, data } = app();
    const loading = loadPageAt("/catalog/data/data.utk.parks");
    expect([frame.asks(), data.asks(), nodes.asks()]).toEqual([1, 1, 0]);
    await frame.arrives();
    await data.arrives();
    await loading;
    expect(loadPageAt("/catalog/data")).toBeNull();
    expect(loadPageAt("/nowhere")).toBeNull();
    // The frame is here: a page beside it asks for its own part alone.
    expect(loadPageAt("/catalog/nodes")).not.toBeNull();
    expect(frame.asks()).toBe(1);
  });

  it("is under the app's base path", () => {
    const base = document.createElement("base");
    base.setAttribute("href", "/app/");
    document.head.appendChild(base);
    try {
      const { nodes } = app();
      expect(loadPageAt("/catalog/nodes")).toBeNull();
      expect(loadPageAt("/app/catalog/nodes")).not.toBeNull();
      expect(nodes.asks()).toBe(1);
    } finally {
      base.remove();
    }
  });

  it("is the page it goes on to, for an address that only does that", async () => {
    const { frame, nodes, routes } = app();
    expect(loadPageAt("/")).not.toBeNull();
    expect([frame.asks(), nodes.asks()]).toEqual([1, 1]);

    const Address = () => <i>{useLocation().pathname}</i>;
    render(<Suspense fallback={<p>waiting</p>}><Routes>{routes}</Routes><Address /></Suspense>, { wrapper: MemoryRouter });
    await frame.arrives();
    await nodes.arrives();
    expect(shown()).toBe("Catalogs: Nodes/catalog/nodes");
  });

  it("opens whole once for each build, though all of it but a window over it loads each time", async () => {
    // The page's first script, which lists the files of its build.
    const list = document.head.appendChild(document.createElement("script"));
    const timesOpened = async (build: string) => {
      list.src = `runtime.${build}.js`;
      mockOpened.length = 0;
      const { frame, nodes } = app();
      const page = loadPageAt("/catalog/nodes");
      await frame.arrives();
      await nodes.arrives();
      await page;
      // As a dataset's details are: no route names the window's part.
      const details = part("Details");
      const over = show(<details.Page />);
      await details.fails();
      expect(screen.queryAllByRole("alert")).toHaveLength(mockOpened.length ? 0 : 1);
      over.unmount();
      return mockOpened.length;
    };
    try {
      expect(await timesOpened("before")).toBe(1);
      // Opened again here, it would open whole forever.
      expect(await timesOpened("before")).toBe(0);
      expect(await timesOpened("after-a-deploy")).toBe(1);
    } finally {
      list.remove();
    }
  });

  it("loads ahead of its turn, and behind a sign-in, without ever failing whoever asked", async () => {
    const { frame, nodes, data } = app();
    window.history.replaceState(null, "", "/catalog/data");
    const behind = loadPagesBehindSignIn("/catalog/nodes");
    const ahead = loadAhead("/catalog/nodes");
    expect(data.asks()).toBe(1);
    await frame.arrives();
    await data.fails();
    await nodes.fails();
    await expect(Promise.all([behind, ahead])).resolves.toBeDefined();
    expect(mockOpened).toEqual([]);
    window.history.replaceState(null, "", "/");
  });
});

describe("a page that only goes on to another", () => {
  it("shows the spinner while that one's part is to come, not an empty page", async () => {
    const gallery = part("Your dataflows");
    setPageRoutes(createRoutesFromElements(<Route path="/projects" element={<gallery.Page />} />));
    const { container, unmount } = render(<Redirect to="/projects" />, { wrapper: MemoryRouter });
    expect(container.querySelector(".spinner-border")).not.toBeNull();
    unmount();

    const loading = loadPageAt("/projects");
    await gallery.arrives();
    await loading;
    const again = render(<Redirect to="/projects" />, { wrapper: MemoryRouter });
    expect(again.container.querySelector(".spinner-border")).toBeNull();
  });
});
