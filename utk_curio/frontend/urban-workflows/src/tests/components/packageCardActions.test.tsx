import React from "react";
import { act, cleanup, render, screen, fireEvent } from "@testing-library/react";
import { PackageCard } from "../../components/packages/publishing/PackageCard";
import type { PackageCardProps } from "../../components/packages/publishing/PackageCard";
import { TooltipLayer } from "../../components/tooltip/TooltipLayer";
import { resetTooltipStore } from "../../components/tooltip/tooltipStore";
import type { PackagePayload } from "../../services/packages";
import { ddrnetPackage } from "../_support/modelPackages";
import { restOn, tooltipOnScreen } from "../_support/tooltipHover";

/**
 * Which action a package card offers is a pure function of its props, and it had
 * no test - even though the labels have been renamed three times in the last
 * twenty commits and the e2e tests key on them.
 *
 * The invariant worth pinning hardest is `curio.builtin@*`: it ships with every
 * instance and cannot be uninstalled or published, so its card must offer
 * nothing at all. A regression there hands users buttons the backend answers
 * with a 4xx.
 */

const pkg = (over: Partial<PackagePayload> = {}): PackagePayload =>
  ({
    dirName: "me.demo@1",
    packageId: "me.demo",
    name: "Demo",
    version: "1.0.0",
    publisher: "Tests",
    description: "",
    templates: [{ id: "me.demo/demo" }],
    lineage: null,
    familyKey: "me.demo@1",
    ...over,
  } as unknown as PackagePayload);

// No publish props here: publishing is not a card action on any surface any
// more (29a4e902 moved it to the catalog pages' detail drawer), so
// `PackageCardProps` no longer declares onPublish/onUnpublish/
// catalogPublishAllowed. They lingered in this file and only tsc could see
// it - jest does not typecheck.
const base = {
  isInstalled: false,
  hasUpdate: false,
  catalogRow: undefined,
  busy: false,
  onInstall: jest.fn(),
  onUpdate: jest.fn(),
};

const renderCard = (over: Partial<PackageCardProps> = {}) =>
  render(<PackageCard {...base} pkg={pkg()} {...over} />);

const button = (name: string) => screen.queryByRole("button", { name });

beforeEach(() => jest.clearAllMocks());

describe("PackageCard - primary action", () => {
  it("offers Add to project when not installed", () => {
    renderCard();
    expect(button("Add to project")).toBeTruthy();
    expect(button("Remove from project")).toBeNull();
  });

  it("offers Remove from project once installed", () => {
    renderCard({ isInstalled: true, onUninstall: jest.fn() });
    expect(button("Remove from project")).toBeTruthy();
    expect(button("Add to project")).toBeNull();
  });

  it("offers Update when installed with a newer catalog version", () => {
    renderCard({
      isInstalled: true,
      hasUpdate: true,
      catalogRow: pkg({ version: "2.0.0" }),
      onUninstall: jest.fn(),
    });
    expect(button("Update")).toBeTruthy();
    expect(button("Add to project")).toBeNull();
  });

  it("hands the catalog row to onUpdate, never to onInstall (#434)", () => {
    // An install of a package already in the store copies nothing, so Update
    // has to be its own action: a replace of the store copy from the catalog.
    const onInstall = jest.fn();
    const onUpdate = jest.fn();
    const catalogRow = pkg({ version: "2.0.0" });
    renderCard({ isInstalled: true, hasUpdate: true, catalogRow, onInstall, onUpdate });
    fireEvent.click(button("Update")!);
    expect(onUpdate).toHaveBeenCalledWith(catalogRow);
    expect(onInstall).not.toHaveBeenCalled();
  });

  it("disables its actions while the drawer is busy", () => {
    renderCard({ busy: true });
    expect(button("Add to project")!.hasAttribute("disabled")).toBe(true);
  });

  it("offers Install beside Remove when the dataflow lists it and the account has no copy", () => {
    // It read as any package of the dataflow, with nothing but Remove, while
    // its nodes could not draw.
    const onInstall = jest.fn();
    renderCard({ isInstalled: true, needsInstall: true, onInstall, onUninstall: jest.fn() });
    expect(button("Remove from project")).toBeTruthy();
    expect(button("Add to project")).toBeNull();
    expect(button("Install")).toHaveAttribute("data-tooltip", "Install Demo in your account");
    fireEvent.click(button("Install")!);
    expect(onInstall).toHaveBeenCalledWith(pkg());
  });

  it("disables Install while its own card is at work", () => {
    renderCard({ isInstalled: true, needsInstall: true, cardActionDir: "me.demo@1" });
    expect(button("Install")).toBeDisabled();
  });

  it("says Installing… where Install stands while Curio installs it by itself, beside Remove", () => {
    renderCard({ isInstalled: true, installing: true, onUninstall: jest.fn() });
    expect(button("Installing…")).toBeDisabled();
    expect(button("Install")).toBeNull();
    expect(button("Remove from project")).toBeEnabled();
  });
});

describe("PackageCard - the square", () => {
  it("says View details in a tooltip", () => {
    renderCard({ onOpenDetails: jest.fn() });
    const square = button("View Demo details")!;
    expect(square).toHaveAttribute("data-tooltip", "View details");
  });

  it("says nothing when there are no details to open", () => {
    renderCard();
    const square = button("View Demo details")!;
    expect(square).toBeDisabled();
    expect(square).not.toHaveAttribute("data-tooltip");
    expect(button("View details")).toBeNull();
  });
});

describe("PackageCard - the square under the pointer", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    resetTooltipStore();
  });

  afterEach(() => {
    act(() => resetTooltipStore());
    cleanup();
    jest.useRealTimers();
  });

  // The layer takes a tooltip's words from the nearest element that asks, and
  // the icon fills the square: an icon that asked too would hold the pointer's
  // tooltip, and the square's would show only to the keyboard.
  it.each<[string, PackagePayload]>([
    ["a node package", pkg()],
    ["a model package", ddrnetPackage()],
  ])("%s: the pointer on the icon in its square reads View details", async (_kind, card) => {
    render(<TooltipLayer />);
    renderCard({ pkg: card, onOpenDetails: jest.fn() });
    const square = button(`View ${card.name} details`)!;
    expect(square.querySelector("[data-tooltip], [data-tooltip-content]")).toBeNull();
    await restOn(square.firstElementChild!);
    expect(tooltipOnScreen()?.textContent).toBe("View details");
  });
});

describe("PackageCard - curio.builtin", () => {
  const builtin = pkg({
    dirName: "curio.builtin@1",
    packageId: "curio.builtin",
    name: "Curio Built-in Nodes",
    readOnly: true,
  });

  it("offers no ACTION buttons at all", () => {
    render(
      <PackageCard
        {...base}
        pkg={builtin}
        isInstalled
        onUninstall={jest.fn()}
      />,
    );
    // Not uninstallable (the backend refuses) and not authorable (readOnly), so
    // every ACTION must be suppressed. The details square is not an action -
    // it is how you read what the package contains, it is on every drawer card
    // in every catalog, and with no handler supplied it renders disabled.
    const actions = screen
      .queryAllByRole("button")
      .filter((el) => !/details$/i.test(el.getAttribute("aria-label") ?? ""));
    expect(actions).toHaveLength(0);
  });
});

describe("PackageCard - no publish control", () => {
  // The card carried Publish / Unpublish, gated on `readOnly !== true`. Both
  // the control and the gate were wrong here:
  //
  //   * the PLACE - publishing puts a package into the catalog everyone on this
  //     Curio shares, which is a decision about the package, not about the
  //     dataflow this card sits in. It lives on the Node Catalog page's detail
  //     drawer now.
  //   * the GATE - `readOnly` is an author's manifest opt-in that almost no
  //     package sets, so `readOnly !== true` matched nearly everything and put
  //     Unpublish on packages that shipped with the deployment. The drawer gates
  //     on `publishable`, which the backend computes from the publisher record
  //     and enforces on the route as well.
  it("offers no Publish, whatever the package", () => {
    renderCard({ isInstalled: true, onUninstall: jest.fn() });
    expect(button("Publish")).toBeNull();
  });

  it("offers no Unpublish, even on a published authorable package", () => {
    renderCard({ isInstalled: true, onUninstall: jest.fn() });
    expect(button("Unpublish")).toBeNull();
  });

  it("still offers the action that IS about this project", () => {
    renderCard({ isInstalled: true, onUninstall: jest.fn() });
    expect(button("Remove from project")).toBeTruthy();
  });
});

describe("PackageCard - dragged onto the canvas", () => {
  // jsdom has no DataTransfer.
  function fakeDataTransfer() {
    const store = new Map<string, string>();
    return {
      effectAllowed: "",
      dropEffect: "",
      get types() {
        return Array.from(store.keys());
      },
      setData: (type: string, value: string) => void store.set(type, value),
      getData: (type: string) => store.get(type) ?? "",
    } as unknown as DataTransfer;
  }
  const card = (container: HTMLElement) => container.querySelector("article[data-pkg-dir]") as HTMLElement;
  /** What a drag of the card carries, as a copy. */
  const dragged = (container: HTMLElement) => {
    const dataTransfer = fakeDataTransfer();
    fireEvent.dragStart(card(container), { dataTransfer });
    expect(dataTransfer.effectAllowed).toBe("copy");
    // Required here, not imported, so the module's absence fails this test
    // alone and not the whole suite.
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { readPackageCardDragPayload } = require("../../services/packages/packageCardDrag");
    const payload = readPackageCardDragPayload(dataTransfer);
    fireEvent.dragEnd(card(container));
    return payload;
  };

  it("drags a card whose package has one node, carrying that node", () => {
    const { container } = render(
      <PackageCard {...base} pkg={pkg({ templates: [{ id: "me.demo/demo@1", label: "Demo Node" }] } as never)} />,
    );
    expect(card(container)).toHaveAttribute("draggable", "true");
    expect(dragged(container)).toMatchObject({
      dirName: "me.demo@1",
      nodes: [{ nodeType: "me.demo/demo@1", label: "Demo Node" }],
    });
  });

  it("drags a card whose package has several nodes, carrying them all for the drop's menu", () => {
    const { container } = render(
      <PackageCard
        {...base}
        pkg={pkg({ templates: [{ id: "me.demo/a@1", label: "A" }, { id: "me.demo/b@1", label: "B" }] } as never)}
      />,
    );
    expect(card(container)).toHaveAttribute("draggable", "true");
    expect(dragged(container)).toMatchObject({
      dirName: "me.demo@1",
      nodes: [
        { nodeType: "me.demo/a@1", label: "A" },
        { nodeType: "me.demo/b@1", label: "B" },
      ],
    });
  });

  it("does not drag a card whose package has no node", () => {
    const { container } = render(<PackageCard {...base} pkg={pkg({ templates: [] } as never)} />);
    expect(card(container)).not.toHaveAttribute("draggable");
  });
});
