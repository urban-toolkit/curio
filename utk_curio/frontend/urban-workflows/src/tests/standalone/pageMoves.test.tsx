/**
 * A move to another page waits for that page's part of the app
 * (`standalone/PageRouter.tsx`, `pages/pageParts.tsx`). Until it is here, the
 * page somebody leaves goes on under its own address. The address must not run
 * ahead: every request of a page names its dataflow by the address
 * (`utils/requestHeaders.ts`), and a start of several backend processes routes
 * it by that name, so a canvas still open under the gallery's address would
 * send its runs to a process that does not own them.
 */
import React, { Suspense } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { Link, Route, createRoutesFromElements, useNavigate, useRoutes } from "react-router-dom";

const mockOpened: { href: string; replace: boolean }[] = [];
jest.mock("../../utils/pageLoad", () => ({
  loadPage: (href: string, replace = false) => mockOpened.push({ href, replace }),
  reloadPage: () => mockOpened.push({ href: "its own address", replace: true }),
}));

import { pagePart, setPageRoutes } from "../../pages/pageParts";
import { PageRouter } from "../../standalone/PageRouter";
import { DATAFLOW_HEADER, requestHeaders } from "../../utils/requestHeaders";

const ID = "11111111-2222-4333-8444-555555555555";

/** The downloads asked for, by page: each settles when the test says. */
let asked: Record<string, { arrive: () => Promise<void>; fail: () => Promise<void> }>;
const part = (name: string) =>
  pagePart(() => new Promise<{ default: React.FC }>((resolve, reject) => {
    asked[name] = {
      arrive: () => act(async () => resolve({ default: () => <h1>{name}</h1> })),
      fail: () => act(async () => reject(new Error("Loading chunk 42 failed"))),
    };
  }));

function Canvas() {
  const navigate = useNavigate();
  return (
    <>
      <h1>canvas</h1>
      <Link to="/projects">Gallery</Link>
      <Link to="/monitor">Monitor</Link>
      <Link to="/settings">Settings</Link>
      <button onClick={() => navigate("/projects", { replace: true })}>In its place</button>
      <button onClick={() => navigate("?view=notebook", { replace: true })}>Notebook</button>
    </>
  );
}

function open() {
  const [Gallery, Monitor] = [part("gallery"), part("monitor")];
  const routes = createRoutesFromElements(
    <>
      <Route path="/dataflow/:id" element={<Canvas />} />
      <Route path="/projects" element={<Gallery />} />
      <Route path="/monitor" element={<Monitor />} />
      <Route path="/settings" element={<h1>settings</h1>} />
    </>,
  );
  setPageRoutes(routes);
  const Pages = () => useRoutes(routes);
  render(<PageRouter><Suspense fallback={<h1>spinner</h1>}><Pages /></Suspense></PageRouter>);
}

/** The page somebody sees, the address it has, and the dataflow its requests name. */
const now = () => ({
  page: screen.getByRole("heading").textContent,
  address: window.location.pathname + window.location.search,
  names: requestHeaders(null)[DATAFLOW_HEADER],
});
const click = (name: string) => fireEvent.click(screen.getByText(name));
const CANVAS = { page: "canvas", address: `/dataflow/${ID}`, names: ID };

let logged: jest.SpyInstance;
beforeEach(() => {
  asked = {};
  mockOpened.length = 0;
  window.sessionStorage.clear();
  window.history.replaceState(null, "", `/dataflow/${ID}`);
  logged = jest.spyOn(console, "error").mockImplementation(() => undefined);
});
afterEach(() => {
  logged.mockRestore();
  setPageRoutes([]);
  window.history.replaceState(null, "", "/");
});

it("the page and its address change together, once the next page's part is here", async () => {
  open();
  click("Gallery");
  expect(now()).toEqual(CANVAS);
  await asked.gallery.arrive();
  expect(now()).toEqual({ page: "gallery", address: "/projects", names: undefined });
});

it("at once, for a page whose part is here", () => {
  open();
  click("Settings");
  expect(now()).toMatchObject({ page: "settings", address: "/settings" });
});

it("in the tab's history as asked: a step on, or in the page's place", async () => {
  open();
  const steps = window.history.length;
  click("In its place");
  await asked.gallery.arrive();
  expect(now()).toMatchObject({ page: "gallery", address: "/projects" });
  expect(window.history.length).toBe(steps);
});

it("of two moves the last is made, whichever part comes first", async () => {
  open();
  click("Gallery");
  click("Monitor");
  await asked.monitor.arrive();
  expect(now()).toMatchObject({ page: "monitor", address: "/monitor" });
  await asked.gallery.arrive();
  expect(now()).toMatchObject({ page: "monitor", address: "/monitor" });
});

it("a move made at once takes the place of one that waits", async () => {
  open();
  click("Gallery");
  click("Settings");
  await asked.gallery.arrive();
  expect(now()).toMatchObject({ page: "settings", address: "/settings" });
});

it("Back takes the place of one that waits too", async () => {
  open();
  click("Settings");
  await act(async () => {
    window.history.replaceState(null, "", `/dataflow/${ID}`);
    fireEvent.popState(window);
  });
  expect(now()).toEqual(CANVAS);
  click("Gallery");
  await act(async () => {
    window.history.replaceState(null, "", "/settings");
    fireEvent.popState(window);
  });
  await asked.gallery.arrive();
  expect(now()).toMatchObject({ page: "settings", address: "/settings" });
});

it("a change of the page's own address, such as its view, is made at once and leaves the move to come", async () => {
  open();
  click("Gallery");
  click("Notebook");
  expect(now()).toEqual({ ...CANVAS, address: `/dataflow/${ID}?view=notebook` });
  await asked.gallery.arrive();
  expect(now()).toMatchObject({ page: "gallery", address: "/projects" });
});

describe("a part that is gone", () => {
  it.each([["Gallery", false], ["In its place", true]])("opens the page whole, by %s, and this one stays until then", async (way, replace) => {
    open();
    click(way);
    await asked.gallery.fail();
    expect(mockOpened).toEqual([{ href: "/projects", replace }]);
    expect(now()).toEqual(CANVAS);
  });

  it("opens it once: the next time the move is made, and the page says what is wrong", async () => {
    open();
    click("Gallery");
    await asked.gallery.fail();
    mockOpened.length = 0;

    click("Gallery");
    await asked.gallery.fail();
    expect(mockOpened).toEqual([]);
    expect(window.location.pathname).toBe("/projects");
    // Asked for once more by the page itself.
    await asked.gallery.fail();
    expect(screen.getByRole("alert")).toHaveTextContent("This page did not load.");
  });
});
