/**
 * The gallery lists Curio's dataflows beside the account's own, by reference:
 * the server says whose each one is (`owner`).
 *
 * The rail has a section By user, right under All dataflows, with Curio and
 * the account. One of Curio's wears By Curio where one's own shows its
 * revision, says no date it was opened, and offers Open dataflow and Copy to
 * my account alone, on its card's menu and in its details, which say how to
 * keep a change. Copy to my account copies it into the account and opens the
 * copy, or says why it could not. An account with no dataflow of its own is
 * told where to start. The harness is projectsKeptForTheVisit.test.tsx's.
 */
import React from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

const mockList = jest.fn();
const mockDuplicate = jest.fn();
const mockShowToast = jest.fn();
const ANA = { name: "Ana Costa", is_guest: false };
/** A guest with sign-in on: a hosted guest. */
const GUEST = { name: "Shared Guest", is_guest: true };
let mockUser: { name: string; is_guest: boolean } = ANA;

function mockSignedIn() {
  return { user: mockUser, signout: jest.fn(), enableUserAuth: true };
}

jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => mockSignedIn(),
}));
// What `useHostedGuest` reads: the same user, as in the app.
jest.mock("../../providers/userContext", () => ({
  ...jest.requireActual("../../providers/userContext"),
  useUserContext: () => mockSignedIn(),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../api/projectsApi", () => ({
  projectsApi: {
    list: (...args: unknown[]) => mockList(...args),
    update: jest.fn(),
    duplicate: (...args: unknown[]) => mockDuplicate(...args),
    delete: jest.fn(),
    create: jest.fn(),
  },
}));
jest.mock("../../NotebookConvertor", () => ({ notebookToTrill: jest.fn() }));
jest.mock("../../components/DataflowThumbnail", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/VersionBadge", () => ({ __esModule: true, default: () => null }));

import ProjectsList from "../../pages/projects/ProjectsList";

const COPY = "Copy to my account";
const HOW_TO_KEEP = "You can open and run it. To keep a change, copy it to your account.";
const NONE_OF_YOUR_OWN = "You have no dataflows of your own yet";

function row(id: string, name: string, over: Record<string, unknown> = {}) {
  return {
    id,
    name,
    slug: id,
    description: null,
    thumbnail_accent: "peach",
    spec_revision: 2,
    last_opened_at: null,
    created_at: "2026-12-20T10:00:00Z",
    updated_at: "2026-12-24T11:00:00Z",
    graph_preview: null,
    owner: "you",
    categories: { source: null, auto: { tags: [], data_type: [] }, hand: {} },
    ...over,
  };
}

/** One of Curio's, as the server lists it: its source, and no date it was opened. */
const LOOP = row("loop", "Linked views: the Loop's tallest buildings", {
  owner: "curio",
  description: "SCOUT's 123 Chicago Loop buildings, in a chart and a map.",
  categories: { source: "example", auto: { tags: ["Autark"], data_type: [] }, hand: { topic: ["Building and energy"] } },
});
const RAIN = row("rain", "netcdf-hourly-rain", {
  owner: "curio",
  categories: { source: "test", auto: { tags: ["Pandas"], data_type: [] }, hand: {} },
});
const OPENED = "2026-12-22T15:00:00Z";
const TREES = row("trees", "Trees near schools", {
  description: "Street trees within 200 m of a school",
  spec_revision: 7,
  last_opened_at: OPENED,
  categories: { source: null, auto: { tags: ["Pandas"], data_type: [] }, hand: {} },
});
/** The account's own first, then Curio's, as the server orders them. */
const LISTED = [TREES, LOOP, RAIN];

function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>;
}

async function renderPage() {
  let utils: ReturnType<typeof render>;
  await act(async () => {
    utils = render(
      <MemoryRouter initialEntries={["/projects"]}>
        <Where />
        <Routes>
          <Route path="/projects" element={<ProjectsList />} />
          <Route path="/dataflow/:id" element={null} />
        </Routes>
      </MemoryRouter>,
    );
  });
  return utils!;
}

const where = () => screen.getByTestId("where").textContent;
const rail = () => screen.getByRole("complementary", { name: "Filter dataflows" });
const railButton = (name: string) =>
  within(rail()).getAllByRole("button").find((b) => b.textContent!.startsWith(name)) as HTMLElement;
const click = (element: HTMLElement) => act(async () => { fireEvent.click(element); });
const cards = () =>
  Array.from(document.querySelectorAll("[data-project-id]")).map((c) => c.getAttribute("data-project-id"));
const card = (id: string) => document.querySelector(`[data-project-id="${id}"]`) as HTMLElement;
/** The badge of a card's strip (`CatalogItemStripHeader`'s slot). */
const badgeOf = (id: string) => card(id).querySelector(".stripBadgeSlot")!.textContent;
/** The actions of a card's menu, in order. */
const menuOf = async (id: string) => {
  await act(async () => { fireEvent.contextMenu(card(id)); });
  return screen.getAllByRole("menuitem");
};
/** The buttons at the foot of the details, in order. */
const detailButtons = () =>
  Array.from(document.querySelectorAll(".drawerCtas button")).map((b) => b.textContent);
const infoRows = () => Array.from(document.querySelectorAll(".infoRowLabel")).map((l) => l.textContent);
const toasts = (variant: string) =>
  mockShowToast.mock.calls.filter(([, shown]) => shown === variant).map(([words]) => words);

let errorSpy: jest.SpyInstance;

beforeEach(() => {
  mockUser = ANA;
  mockList.mockReset();
  mockList.mockResolvedValue(LISTED);
  mockDuplicate.mockReset();
  mockDuplicate.mockResolvedValue({ id: "copy" });
  mockShowToast.mockReset();
  errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  errorSpy.mockRestore();
});

describe("the rail's By user", () => {
  test("comes right under All dataflows, with Curio and the account, each with its count", async () => {
    await renderPage();

    expect(within(rail()).getAllByRole("button").slice(0, 3).map((b) => b.textContent)).toEqual([
      "All dataflows3", "Curio2", "Ana Costa (you)1",
    ]);
    const sections = Array.from(rail().querySelectorAll(".railLabel")).map((l) => l.textContent);
    expect(sections.slice(0, 2)).toEqual(["By user", "By source"]);
    // In place of the row that filtered by one's own before.
    expect(railButton("Your dataflows")).toBeUndefined();
  });

  test("shows each side alone, combined with the other sections, and a second click clears it", async () => {
    await renderPage();

    await click(railButton("Curio"));
    expect(cards()).toEqual(["loop", "rain"]);
    // Picking the other replaces it: one entry per section.
    await click(railButton("Ana Costa (you)"));
    expect(cards()).toEqual(["trees"]);
    await click(railButton("Ana Costa (you)"));
    expect(cards()).toEqual(["trees", "loop", "rain"]);

    await click(railButton("Curio"));
    await click(railButton("Pandas"));
    expect(cards()).toEqual(["rain"]);
  });

  test("keeps both rows with nothing in them, so a filter never takes away whose they are", async () => {
    await renderPage();

    await click(railButton("Autark"));
    expect(railButton("Curio").textContent).toBe("Curio1");
    expect(railButton("Ana Costa (you)").textContent).toBe("Ana Costa (you)0");
  });

  test("lists the account alone on a Curio that ships no dataflow", async () => {
    mockList.mockResolvedValue([TREES]);
    await renderPage();

    expect(railButton("Ana Costa (you)").textContent).toBe("Ana Costa (you)1");
    expect(railButton("Curio")).toBeUndefined();
    expect(screen.getByText("Your dataflows. Open one to keep working on it, or start a new one.")).toBeTruthy();
  });

  test("a new account lands on All dataflows, with Curio's on the page", async () => {
    mockList.mockResolvedValue([LOOP, RAIN]);
    await renderPage();

    expect(railButton("All dataflows").getAttribute("aria-pressed")).toBe("true");
    expect(railButton("Ana Costa (you)").textContent).toBe("Ana Costa (you)0");
    expect(cards()).toEqual(["loop", "rain"]);
  });
});

test("the page says whose dataflows it lists", async () => {
  await renderPage();
  expect(
    screen.getByText("Your dataflows and Curio's. Open one to see its results, or start a new one."),
  ).toBeTruthy();
});

describe("a card", () => {
  test("of Curio's wears By Curio, and no date it was opened", async () => {
    // Even if an answer held one: it is no one's who asks.
    mockList.mockResolvedValue([{ ...LOOP, last_opened_at: OPENED }]);
    await renderPage();

    expect(badgeOf("loop")).toBe("By Curio");
    expect(card("loop").querySelector(".cardSub")!.textContent).toBe(LOOP.description);
    expect(card("loop").textContent).not.toContain("Rev");
  });

  test("of Curio's with no description says nothing in its place, not a revision", async () => {
    await renderPage();
    expect(card("rain").querySelector(".cardSub")!.textContent).toBe("");
  });

  test("of one's own keeps its revision and its date", async () => {
    await renderPage();

    expect(badgeOf("trees")).toBe("Rev 7");
    expect(card("trees").querySelector(".cardSub")!.textContent).toBe(
      `${TREES.description} · ${new Date(OPENED).toLocaleDateString()}`,
    );
  });
});

describe("what may be done to one", () => {
  test("Curio's offers Open dataflow and Copy to my account alone, on its menu and in its details", async () => {
    await renderPage();
    const items = await menuOf("loop");

    expect(items.map((i) => i.textContent)).toEqual(["Open dataflow", COPY]);
    // The right-click selected it, so its details are open beside the menu.
    expect(screen.getByRole("heading", { name: LOOP.name })).toBeTruthy();
    expect(detailButtons()).toEqual(["Open dataflow", COPY]);
  });

  test("one's own keeps every action, and no copy to the account it is in", async () => {
    await renderPage();
    const items = await menuOf("trees");

    const all = ["Open dataflow", "Rename", "Edit categories", "Duplicate", "Delete"];
    expect(items.map((i) => i.textContent)).toEqual(all);
    expect(detailButtons()).toEqual(all);
  });
});

describe("the details", () => {
  test("of Curio's say whose it is and how to keep a change", async () => {
    await renderPage();
    await click(card("loop"));

    expect(document.querySelector(".drawerBadgesRow")!.textContent).toBe("By Curio");
    expect(document.querySelector(".drawerDescription")!.textContent).toBe(`${LOOP.description} ${HOW_TO_KEEP}`);
    const rows = Array.from(document.querySelectorAll(".infoRow")).map((r) => r.textContent);
    expect(rows).toEqual(expect.arrayContaining(["SourceExamples", "TopicBuilding and energy"]));
    expect(infoRows()).not.toContain("Last opened");
    expect(infoRows()).not.toContain("Revision");
  });

  test("of Curio's with no description say how to keep a change all the same", async () => {
    await renderPage();
    await click(card("rain"));
    expect(document.querySelector(".drawerDescription")!.textContent).toBe(HOW_TO_KEEP);
  });

  test("of one's own say it is yours, its revision and when it was opened, and nothing of a copy", async () => {
    await renderPage();
    await click(card("trees"));

    expect(Array.from(document.querySelectorAll(".drawerBadgesRow > *")).map((b) => b.textContent)).toEqual([
      "Yours", "Rev 7",
    ]);
    expect(document.querySelector(".drawerDescription")!.textContent).toBe(TREES.description);
    expect(infoRows()).toEqual(expect.arrayContaining(["Source", "Revision", "Last opened"]));
  });
});

describe("Copy to my account", () => {
  test("from the menu copies the dataflow, and opens the copy", async () => {
    await renderPage();
    const items = await menuOf("loop");
    await click(items[1]);

    expect(mockDuplicate.mock.calls).toEqual([["loop"]]);
    expect(where()).toBe("/dataflow/copy");
    expect(toasts("error")).toEqual([]);
  });

  test("from the details asks once, however often it is pressed while the copy is made", async () => {
    let made!: (copy: unknown) => void;
    mockDuplicate.mockImplementation(() => new Promise((resolve) => { made = resolve; }));
    await renderPage();
    await click(card("loop"));

    const button = screen.getByRole("button", { name: COPY });
    await click(button);
    expect(button).toBeDisabled();
    await click(button);
    // The menu asks for no second copy either.
    const items = await menuOf("loop");
    await click(items[1]);
    expect(mockDuplicate).toHaveBeenCalledTimes(1);
    expect(where()).toBe("/projects");

    await act(async () => made({ id: "copy" }));
    expect(where()).toBe("/dataflow/copy");
  });

  test("made once the page was left, it opens nothing over the page the person went to", async () => {
    let made!: (copy: unknown) => void;
    mockDuplicate.mockImplementation(() => new Promise((resolve) => { made = resolve; }));
    await renderPage();
    await click(card("loop"));
    await click(screen.getByRole("button", { name: COPY }));
    await click(screen.getByRole("button", { name: "Open dataflow" }));
    expect(where()).toBe("/dataflow/loop");

    await act(async () => made({ id: "copy" }));
    expect(where()).toBe("/dataflow/loop");
  });

  test("refused, it says why and stays in the gallery", async () => {
    mockDuplicate.mockRejectedValue(new Error("No space left on device."));
    await renderPage();
    await click(card("loop"));
    await click(screen.getByRole("button", { name: COPY }));

    expect(toasts("error")).toEqual(["No space left on device."]);
    expect(where()).toBe("/projects");
    expect(screen.getByRole("button", { name: COPY })).toBeEnabled();
  });

  test("made without some of its files, it says so and opens all the same", async () => {
    const why = "The files of Loop buildings could not be copied: No space left on device.";
    mockDuplicate.mockResolvedValue({ id: "copy", files_not_copied: why });
    await renderPage();
    const items = await menuOf("loop");
    await click(items[1]);

    expect(toasts("warning")).toEqual([`Copied "${LOOP.name}" to your account. ${why}`]);
    expect(where()).toBe("/dataflow/copy");
  });

  test("tells a hosted guest to sign in, before anything is sent", async () => {
    mockUser = GUEST;
    mockList.mockResolvedValue([LOOP]);
    await renderPage();
    await click(screen.getByRole("button", { name: COPY }));

    expect(mockShowToast.mock.calls).toEqual([["Sign in to copy dataflows.", "warning"]]);
    expect(mockDuplicate).not.toHaveBeenCalled();
    expect(where()).toBe("/projects");
  });
});

describe("the filter on one's own", () => {
  test("with none of one's own says where to start, and leads to Curio's", async () => {
    mockList.mockResolvedValue([LOOP, RAIN]);
    await renderPage();
    await click(railButton("Ana Costa (you)"));

    expect(cards()).toEqual([]);
    expect(screen.getByRole("heading", { name: NONE_OF_YOUR_OWN })).toBeTruthy();
    expect(
      screen.getByText(
        "Open one of Curio's to see how it works. Copy it to your account to change it and keep your changes.",
      ),
    ).toBeTruthy();
    expect(screen.queryByText("No dataflows match the current filters.")).toBeNull();

    await click(screen.getByRole("button", { name: "See Curio's dataflows" }));
    expect(railButton("Curio").getAttribute("aria-pressed")).toBe("true");
    expect(cards()).toEqual(["loop", "rain"]);
  });

  test("leads to all of Curio's, whatever was searched for", async () => {
    mockList.mockResolvedValue([LOOP, RAIN]);
    await renderPage();
    const search = screen.getByPlaceholderText("Search projects…") as HTMLInputElement;
    await act(async () => { fireEvent.change(search, { target: { value: "no such dataflow" } }); });
    await click(railButton("Ana Costa (you)"));
    await click(screen.getByRole("button", { name: "See Curio's dataflows" }));

    expect(search.value).toBe("");
    expect(cards()).toEqual(["loop", "rain"]);
  });

  test("with some, none of which a search finds, says the filters match none", async () => {
    await renderPage();
    await act(async () => {
      fireEvent.change(screen.getByPlaceholderText("Search projects…"), { target: { value: "Loop" } });
    });
    await click(railButton("Ana Costa (you)"));

    expect(screen.getByText("No dataflows match the current filters.")).toBeTruthy();
    expect(screen.queryByText(NONE_OF_YOUR_OWN)).toBeNull();
  });
});
