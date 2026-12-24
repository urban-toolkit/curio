/**
 * A dashboard's page served with its data is that dashboard for as long as it
 * is open (`standalone/PageRouter.tsx`). Each way out of it loads the address
 * it goes to, as a page of its own, and nothing else opens in the page: a
 * canvas opened there would take the page's data for the server's answers.
 *
 * The browser asks nothing more as such a load closes the page, since the page
 * asks about an unsaved layout in its own dialog. Back to the dashboard loads
 * it again, so it never shows what it was left with. A page that reads its data
 * from the server moves in place.
 */
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { Link, Route, Routes, useNavigate } from "react-router-dom";

/** Each page load the page asked for, and whether the browser would have
 *  asked first about the unsaved work the page holds. */
const mockLoads: { href: string; replace: boolean; asked: boolean }[] = [];

/** Each load of the address the page has, and whether the browser would have
 *  asked first. */
const mockLoadsAgain: { address: string; asked: boolean }[] = [];

/** Whether the page asks first as the browser closes it. */
function mockClosingAsks(): boolean {
  const closing = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(closing);
  return closing.defaultPrevented;
}

function mockAddress(): string {
  return window.location.pathname;
}

// jsdom loads no page. This tells the open page that it closes, as a browser
// does at a load, and leaves it open.
jest.mock("../../utils/pageLoad", () => ({
  loadPage: (href: string, replace = false) => {
    mockLoads.push({ href, replace, asked: mockClosingAsks() });
  },
  reloadPage: () => {
    mockLoadsAgain.push({ address: mockAddress(), asked: mockClosingAsks() });
  },
}));

import { useLeavePageGuard } from "../../providers/flow/useSaveState";
import { PageRouter } from "../../standalone/PageRouter";
import { resetEmbeddedDashboardForTests } from "../../standalone/dashboardPayload";

const ID = "11111111-2222-3333-4444-555555555555";
const PAYLOAD_ID = "curio-dashboard-payload";
const META = { projectId: ID, name: "Chicago trips" };
const WITH_ITS_DATA = {
  meta: META,
  spec: { dataflow: { nodes: [], edges: [] } },
  outputs: {},
  outputRefs: [],
};
const REFUSED = {
  meta: META,
  refused: { status: 413, message: "This dashboard needs 31.0 MB of data embedded in the page." },
};

/** The page as the page server served it, with *payload* inside. */
function serve(payload: object) {
  const element = document.createElement("script");
  element.id = PAYLOAD_ID;
  element.type = "application/json";
  element.textContent = JSON.stringify(payload);
  document.body.appendChild(element);
  resetEmbeddedDashboardForTests();
}

/** A dashboard whose layout is unsaved, with its ways out: a link, a button,
 *  and a button whose page takes this one's place in the tab's history. */
function Dashboard() {
  useLeavePageGuard(null, true);
  const navigate = useNavigate();
  return (
    <>
      <Link to={`/dataflow/${ID}`}>Open dataflow</Link>
      <button onClick={() => navigate("/projects")}>Projects</button>
      <button onClick={() => navigate("/auth/signin", { replace: true })}>Sign in</button>
    </>
  );
}

function openTheDashboard() {
  render(
    <PageRouter>
      <Routes>
        <Route path="/dashboard/:id" element={<Dashboard />} />
        <Route path="*" element={<div data-testid="another-page" />} />
      </Routes>
    </PageRouter>,
  );
}

/** The browser shows the page again as Back or Forward leads to it: from its
 *  memory, as it was left (*asLeft*), or loaded anew. */
function showAgain(asLeft: boolean) {
  fireEvent(window, new PageTransitionEvent("pageshow", { persisted: asLeft }));
}

/** Back or Forward gives the page *address*, and loads nothing. */
function moveTheAddressTo(address: string) {
  window.history.replaceState(null, "", address);
  fireEvent.popState(window);
}

const WAYS_OUT: [string, string, string, boolean][] = [
  ["a link", "Open dataflow", `/dataflow/${ID}`, false],
  ["a button", "Projects", "/projects", false],
  ["a button that replaces the page", "Sign in", "/auth/signin", true],
];

beforeEach(() => {
  window.history.replaceState(null, "", `/dashboard/${ID}`);
});

afterEach(() => {
  mockLoads.length = 0;
  mockLoadsAgain.length = 0;
  document.getElementById(PAYLOAD_ID)?.remove();
  document.querySelectorAll("base").forEach((element) => element.remove());
  resetEmbeddedDashboardForTests();
  window.history.replaceState(null, "", "/");
});

describe.each([
  ["served with its data", WITH_ITS_DATA],
  ["the server refused", REFUSED],
])("a dashboard %s", (_which, payload) => {
  beforeEach(() => serve(payload));

  test.each(WAYS_OUT)("%s loads its page, once, and opens nothing in this one", (_way, label, href, replace) => {
    openTheDashboard();

    fireEvent.click(screen.getByText(label));

    expect(mockLoads).toEqual([{ href, replace, asked: false }]);
    // The dashboard stays until the next page is here.
    expect(screen.getByText("Open dataflow")).toBeTruthy();
    expect(screen.queryByTestId("another-page")).toBeNull();
    expect(window.location.pathname).toBe(`/dashboard/${ID}`);
  });

  test("closing the tab still asks about an unsaved layout, after a load that never came too", () => {
    openTheDashboard();
    expect(mockClosingAsks()).toBe(true);

    fireEvent.click(screen.getByText("Projects"));

    expect(mockLoads).toEqual([{ href: "/projects", replace: false, asked: false }]);
    expect(mockClosingAsks()).toBe(true);
  });

  test.each(WAYS_OUT)("Back to it after %s loads it again, and asks nothing of the layout left behind", (_way, label) => {
    openTheDashboard();
    fireEvent.click(screen.getByText(label));

    showAgain(true);

    expect(mockLoadsAgain).toEqual([{ address: `/dashboard/${ID}`, asked: false }]);
  });

  test("a way out clicked before the page had finished loading loads nothing again", () => {
    openTheDashboard();
    fireEvent.click(screen.getByText("Open dataflow"));

    showAgain(false);

    expect(mockLoadsAgain).toEqual([]);
  });

  test("Back to it from another site leaves it as it was left", () => {
    openTheDashboard();

    showAgain(true);

    expect(mockLoadsAgain).toEqual([]);
  });

  test("another page's address that Back or Forward gives it loads, and asks nothing", () => {
    openTheDashboard();

    moveTheAddressTo(`/dataflow/${ID}`);

    expect(mockLoadsAgain).toEqual([{ address: `/dataflow/${ID}`, asked: false }]);
  });

  test("a place within it that Back or Forward gives it loads nothing", () => {
    openTheDashboard();

    moveTheAddressTo(`/dashboard/${ID}#the-map`);

    expect(mockLoadsAgain).toEqual([]);
  });

  test.each(WAYS_OUT)("under a base path, %s loads its page with that path, once", (_way, label, href, replace) => {
    const base = document.createElement("base");
    base.setAttribute("href", "/app/");
    document.head.appendChild(base);
    window.history.replaceState(null, "", `/app/dashboard/${ID}`);
    openTheDashboard();
    // What the browser opens in a new tab, which goes through no router.
    expect(screen.getByText("Open dataflow").getAttribute("href")).toBe(`/app/dataflow/${ID}`);

    fireEvent.click(screen.getByText(label));

    expect(mockLoads).toEqual([{ href: `/app${href}`, replace, asked: false }]);
  });
});

test.each(WAYS_OUT)("on a page that reads its data from the server, %s moves in place", (_way, label, href) => {
  openTheDashboard();

  fireEvent.click(screen.getByText(label));

  expect(mockLoads).toEqual([]);
  expect(screen.getByTestId("another-page")).toBeTruthy();
  expect(window.location.pathname).toBe(href);

  moveTheAddressTo(`/dashboard/${ID}`);
  showAgain(true);

  expect(screen.getByText("Open dataflow")).toBeTruthy();
  expect(mockLoadsAgain).toEqual([]);
});
