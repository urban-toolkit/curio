/**
 * The right-click menu every browse grid now shares (#285), and a canvas
 * node's menu is (nodeMenu.test.tsx).
 *
 * Only the projects page answered a right-click; the Node, Data and Agent
 * Catalogs let the event through to the browser, so the same gesture on the
 * same-shaped card produced an app menu on one page and Back/Reload/View Page
 * Source on the other three. The menu markup lived inline in `ProjectsList`,
 * which is why nothing else could have one without copying it.
 *
 * Two halves are checked here: the component's own behaviour, and - read from
 * disk, the established pattern in this directory for claims about what a file
 * does not contain - that all four grids actually reach for it.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import "@testing-library/jest-dom";
import { faGear } from "@fortawesome/free-solid-svg-icons";

import { CardContextMenu } from "../../components/catalog/CardContextMenu";
import { escapeAnswered } from "../../components/ModalShell";

const SRC = path.resolve(__dirname, "../..");
const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf8");

/** The Model Catalog's grid and cards are the Node Catalog's
 *  (`pages/models/ModelCatalogBrowse.tsx` renders `NodeCatalogBrowse` with
 *  `packageKind="model"`, checked in catalogDrawerParity.test.ts). */
const GRIDS = [
  "pages/projects/ProjectsList.tsx",
  "pages/catalog/NodeCatalogBrowse.tsx",
  "pages/dataCatalog/DataCatalogBrowse.tsx",
  "pages/agents/AgentCatalogBrowse.tsx",
  "pages/skills/SkillCatalogBrowse.tsx",
  "pages/scenarios/ScenarioCatalogBrowse.tsx",
];

const CARDS = [
  "pages/catalog/PackageBrowseCard.tsx",
  "pages/dataCatalog/DataCatalogBrowseCard.tsx",
  "pages/agents/AgentCatalogBrowseCard.tsx",
  "pages/skills/SkillCatalogBrowseCard.tsx",
  "pages/scenarios/ScenarioCatalogBrowseCard.tsx",
];

describe("CardContextMenu", () => {
  test("renders one menu item per action", () => {
    render(
      <CardContextMenu
        x={10}
        y={20}
        ariaLabel="Dataset actions"
        items={[
          { id: "add-to-all-projects", label: "Add to all projects" },
          { id: "view-details", label: "View details" },
        ]}
        onSelect={jest.fn()}
        onDismiss={jest.fn()}
      />,
    );
    const menu = screen.getByRole("menu", { name: "Dataset actions" });
    expect(
      screen.getAllByRole("menuitem").map((el) => el.textContent),
    ).toEqual(["Add to all projects", "View details"]);
    // Positioned where the event was, not where the card is.
    expect(menu).toHaveStyle({ position: "fixed", top: "20px", left: "10px" });
  });

  test("choosing an item reports the id and closes the menu", async () => {
    const onSelect = jest.fn();
    const onDismiss = jest.fn();
    render(
      <CardContextMenu
        x={0}
        y={0}
        ariaLabel="Package actions"
        items={[{ id: "view-details", label: "View details" }]}
        onSelect={onSelect}
        onDismiss={onDismiss}
      />,
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "View details" }));
    expect(onSelect).toHaveBeenCalledWith("view-details");
    expect(onDismiss).toHaveBeenCalled();
  });

  test("Escape closes it", async () => {
    // The projects page's inline menu had no Escape at all. Putting the
    // dismissal rules in the component means a new surface cannot forget them.
    const onDismiss = jest.fn();
    render(
      <CardContextMenu
        x={0}
        y={0}
        ariaLabel="Agent actions"
        items={[{ id: "view-details", label: "View details" }]}
        onSelect={jest.fn()}
        onDismiss={onDismiss}
      />,
    );
    await userEvent.keyboard("{Escape}");
    expect(onDismiss).toHaveBeenCalled();
  });

  test("a click anywhere else closes it", async () => {
    const onDismiss = jest.fn();
    render(
      <>
        <button type="button">elsewhere</button>
        <CardContextMenu
          x={0}
          y={0}
          ariaLabel="Agent actions"
          items={[{ id: "view-details", label: "View details" }]}
          onSelect={jest.fn()}
          onDismiss={onDismiss}
        />
      </>,
    );
    await userEvent.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(onDismiss).toHaveBeenCalled();
  });

  test("an empty action list renders nothing", () => {
    // An installed, up-to-date package with details already open has nothing
    // to offer, and an empty box hanging off the cursor is worse than the
    // browser menu it replaced.
    const { container } = render(
      <CardContextMenu
        x={0}
        y={0}
        ariaLabel="Package actions"
        items={[]}
        onSelect={jest.fn()}
        onDismiss={jest.fn()}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  test("its overlay layer stacks over the canvas's catalog drawers", () => {
    // A card dropped from a drawer opens the menu of its package's nodes over
    // that drawer, whose scrim covers the canvas; on the page's own layer the
    // menu sat under the scrim, out of reach.
    render(
      <>
        <CardContextMenu
          x={0}
          y={0}
          ariaLabel="Wheelhouse Pair nodes"
          layer="overlay"
          items={[{ id: "first", label: "Pair First Probe" }]}
          onSelect={jest.fn()}
          onDismiss={jest.fn()}
        />
        <CardContextMenu
          x={0}
          y={0}
          ariaLabel="Package actions"
          items={[{ id: "view-details", label: "View details" }]}
          onSelect={jest.fn()}
          onDismiss={jest.fn()}
        />
      </>,
    );
    expect(screen.getByRole("menu", { name: "Wheelhouse Pair nodes" }).style.zIndex).toBe("var(--curio-z-modal)");
    expect(screen.getByRole("menu", { name: "Package actions" }).style.zIndex).toBe("9999");
  });

  test("a menu that would cross the window's right or bottom edge opens inside it", () => {
    // A package can have many nodes (curio.builtin has sixteen), and a menu
    // opened near an edge ran off the window, its last rows out of reach.
    const box = { width: 200, height: 300, top: 0, left: 0, right: 200, bottom: 300, x: 0, y: 0 };
    const measured = jest
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue({ ...box, toJSON: () => box } as DOMRect);
    try {
      render(
        <CardContextMenu
          x={window.innerWidth - 50}
          y={window.innerHeight - 40}
          ariaLabel="Wheelhouse Pair nodes"
          items={[{ id: "first", label: "Pair First Probe" }]}
          onSelect={jest.fn()}
          onDismiss={jest.fn()}
        />,
      );
      expect(screen.getByRole("menu")).toHaveStyle({
        left: `${window.innerWidth - 8 - 200}px`,
        top: `${window.innerHeight - 8 - 300}px`,
        // Taller than the window, it scrolls.
        maxHeight: `${window.innerHeight - 16}px`,
        overflowY: "auto",
      });
    } finally {
      measured.mockRestore();
    }
  });

  test("menu rows are buttons, not clickable divs", () => {
    // They are actions; as divs they were unreachable by keyboard and
    // announced as nothing.
    render(
      <CardContextMenu
        x={0}
        y={0}
        ariaLabel="Dataflow actions"
        items={[{ id: "delete", label: "Delete", destructive: true }]}
        onSelect={jest.fn()}
        onDismiss={jest.fn()}
      />,
    );
    const row = screen.getByRole("menuitem", { name: "Delete" });
    expect(row.tagName).toBe("BUTTON");
    expect(row).toHaveStyle({ color: "var(--curio-danger)" });
  });

  test("a row has its icon, a setting says On or Off, and a line sets a row apart", () => {
    render(
      <CardContextMenu
        x={0}
        y={0}
        ariaLabel="Node menu"
        items={[
          { id: "settings", label: "Node settings", icon: faGear },
          { id: "save", label: "Save output", checked: false },
          { id: "pin", label: "Pin to dashboard", checked: true },
          { id: "delete", label: "Delete node", apart: true },
        ]}
        onSelect={jest.fn()}
        onDismiss={jest.fn()}
      />,
    );
    expect(screen.getByRole("menuitem", { name: "Node settings" }).querySelector("svg.fa-gear")).not.toBeNull();
    const save = screen.getByRole("menuitemcheckbox", { name: "Save output" });
    const pin = screen.getByRole("menuitemcheckbox", { name: "Pin to dashboard" });
    expect(save).toHaveAttribute("aria-checked", "false");
    expect(save).toHaveTextContent(/Off$/);
    expect(pin).toHaveAttribute("aria-checked", "true");
    expect(pin).toHaveTextContent(/On$/);
    const line = screen.getByRole("separator");
    expect(line.nextElementSibling).toBe(screen.getByRole("menuitem", { name: "Delete node" }));
  });
});

describe("the keyboard in a menu", () => {
  const ITEMS = [
    { id: "run", label: "Run", disabled: true },
    { id: "rename", label: "Rename" },
    { id: "about", label: "About" },
    { id: "delete", label: "Delete" },
  ];

  /** A menu that opens over a page with a field, which had the focus: by its
   *  key, or with the mouse. */
  function openOver(onSelect: (id: string) => void = jest.fn(), by: "key" | "mouse" = "key") {
    function Page() {
      const [open, setOpen] = React.useState(false);
      const [renaming, setRenaming] = React.useState(false);
      return (
        <>
          <button type="button" onContextMenu={() => setOpen(true)}>card</button>
          <button type="button">elsewhere</button>
          {renaming ? <input aria-label="Name" autoFocus /> : null}
          {open ? (
            <CardContextMenu
              x={0}
              y={0}
              ariaLabel="Card actions"
              items={ITEMS}
              onSelect={(id) => {
                onSelect(id);
                if (id === "rename") setRenaming(true);
              }}
              onDismiss={() => setOpen(false)}
            />
          ) : null}
        </>
      );
    }
    render(<Page />);
    const card = screen.getByRole("button", { name: "card" });
    act(() => card.focus());
    if (by === "key") fireEvent.keyDown(card, { key: "ContextMenu" });
    else fireEvent.pointerDown(card, { button: 2 });
    fireEvent.contextMenu(card);
    return card;
  }
  const row = (name: string) => screen.getByRole("menuitem", { name });

  test("opened with the mouse, it rings no row, and its keys work at once", async () => {
    const card = openOver(jest.fn(), "mouse");
    expect(screen.getByRole("menu")).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(row("Rename")).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(card).toHaveFocus();
  });

  test("the menu takes the focus at its first row that can be chosen, and the arrows, Home and End move it", async () => {
    openOver();
    expect(row("Rename")).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(row("About")).toHaveFocus();
    await userEvent.keyboard("{End}");
    expect(row("Delete")).toHaveFocus();
    // Past the last row is the first one, and back.
    await userEvent.keyboard("{ArrowDown}");
    expect(row("Rename")).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(row("Delete")).toHaveFocus();
    await userEvent.keyboard("{Home}");
    expect(row("Rename")).toHaveFocus();
  });

  test.each(["{Escape}", "{Tab}"])("%s closes it, and the focus goes back where it was", async (key) => {
    const card = openOver();
    await userEvent.keyboard(key);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(card).toHaveFocus();
  });

  test("Escape is the menu's alone: whatever closes on it under the menu leaves it", async () => {
    const answered: boolean[] = [];
    const listen = (event: KeyboardEvent) => answered.push(escapeAnswered(event));
    window.addEventListener("keydown", listen);
    openOver();
    await userEvent.keyboard("{Escape}");
    window.removeEventListener("keydown", listen);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(answered).toEqual([true]);
  });

  test("Enter chooses the row, and the focus goes back where it was", async () => {
    const onSelect = jest.fn();
    const card = openOver(onSelect);
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(onSelect.mock.calls).toEqual([["about"]]);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(card).toHaveFocus();
  });

  test("a field the choice opens keeps the focus it took", async () => {
    // A field that renames keeps its name on blur: taking its focus back
    // would close it as it opens.
    openOver();
    await userEvent.keyboard("{Enter}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveFocus();
  });
});

describe("what closes a menu", () => {
  function open(over: Partial<React.ComponentProps<typeof CardContextMenu>> = {}) {
    const onDismiss = jest.fn();
    render(
      <>
        <button type="button">elsewhere</button>
        <CardContextMenu
          x={0}
          y={0}
          ariaLabel="Card actions"
          items={[{ id: "about", label: "About" }]}
          onSelect={jest.fn()}
          onDismiss={onDismiss}
          {...over}
        />
      </>,
    );
    return onDismiss;
  }

  test("a press anywhere else, before its click, so a second right-click never leaves two menus", () => {
    const onDismiss = open();
    fireEvent.pointerDown(screen.getByRole("menuitem"));
    expect(onDismiss).not.toHaveBeenCalled();
    fireEvent.pointerDown(screen.getByRole("button", { name: "elsewhere" }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  test("the wheel over anything but the menu, which moves what it was opened on", () => {
    const onDismiss = open();
    fireEvent.wheel(screen.getByRole("menuitem"));
    expect(onDismiss).not.toHaveBeenCalled();
    fireEvent.wheel(document.body);
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  test("not the button that opened it, whose own press closes it", () => {
    const button = document.createElement("button");
    document.body.appendChild(button);
    const onDismiss = open({ opener: button });
    fireEvent.pointerDown(button);
    fireEvent.click(button);
    expect(onDismiss).not.toHaveBeenCalled();
    button.remove();
  });
});

describe("every browse grid opens one", () => {
  test("every listed grid renders the shared menu", () => {
    for (const grid of GRIDS) {
      const tsx = read(grid);
      expect(tsx).toMatch(/<CardContextMenu\b/);
    }
  });

  test("no grid hand-rolls a menu of its own", () => {
    // The projects page's version was written inline, with its own document
    // click listener and its own item styles.
    for (const grid of GRIDS) {
      const tsx = read(grid);
      expect(tsx).not.toContain("--curio-shadow-context-menu");
      expect(tsx).not.toContain("ctxItemStyle");
    }
  });

  test("the catalog cards accept the gesture", () => {
    for (const card of CARDS) {
      expect(read(card)).toContain("onContextMenu={onContextMenu}");
    }
  });

  test("each grid stops the browser from answering first", () => {
    for (const grid of GRIDS) {
      const tsx = read(grid);
      const handler = tsx.slice(tsx.indexOf("onContextMenu={(e) => {"));
      expect(handler).toContain("e.preventDefault();");
    }
  });
});
