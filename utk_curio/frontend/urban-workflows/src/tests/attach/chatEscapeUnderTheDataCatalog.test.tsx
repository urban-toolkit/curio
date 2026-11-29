/**
 * One Escape with the Data Catalog drawer open over the agents' chat closes
 * the drawer alone, and the chat stays; the next Escape closes the chat.
 *
 * Step 7.4 of the agent chat plan, from the leaner chat's dev check on dev
 * 0.17.445 (side finding 6): an editor opened his Data Catalog drawer over his
 * chat and pressed Escape once, and his chat closed with the drawer. The 11-28
 * check had seen the same steps leave the chat open.
 *
 * The chat and the drawer each close on an Escape that their listener on
 * `window` hears, and one Escape reaches both, in the order they were added.
 * A catalog drawer holds no layer of the modal stack, so the chat stood down
 * only when the drawer's listener had run first and answered the Escape
 * (`escapeAnswered`). The chat adds its listener again whenever its close is a
 * new function, which the agents' provider makes each time its value changes
 * (a turn, the list read again): with nothing changed in the chat since the
 * drawer opened, the chat's listener ran first and closed the chat.
 *
 * Both orders are tried. Each listener commits what it did as it returns, as a
 * browser does (`commitAfterEachListener`), and the drawer closes as its
 * provider closes it. Pinned, the drawer is no modal: the page keeps its keys
 * beside it, and Escape leaves it open.
 *
 * The real chat panel, Data Catalog drawer and ModalShell; the flow, the
 * toasts, the hosted guest check, the palette, the packages API and the
 * catalog's routes are mocked.
 */
import React, { useCallback, useState } from "react";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import { MemoryRouter } from "react-router-dom";

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    playAllNodes: () => undefined,
    projectDirty: false,
    projectId: null,
    viewerMode: "owner",
    projectName: "Libraries",
    outputs: [],
    nodes: [],
    defaultSaveOutputDataset: false,
    pendingInstalls: [],
    ensureProjectId: async () => null,
    setDataflowDatasets: () => undefined,
    beginPendingInstall: () => undefined,
    endPendingInstall: () => undefined,
  }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: () => undefined }),
}));
jest.mock("../../components/apiSettings/useHostedGuest", () => ({
  useHostedGuest: () => false,
  hostedGuestSignInNote: (action: string) => `Sign in to ${action}.`,
}));
jest.mock("../../utils/saveOutputDataset", () => ({ buildSaveableLiveOutputs: () => undefined }));
jest.mock("../../providers/DatasetPaletteContext", () => ({
  useDatasetPalette: () => ({
    datasetRevealId: null,
    setDatasetRevealId: () => undefined,
    installedComputedByProducer: new Map(),
    datasetsById: new Map(),
  }),
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));

import { AgentChatPanel } from "../../components/agents/attach/AgentChatPanel";
import { DatasetCatalogDrawer } from "../../components/datasets/catalog/DatasetCatalogDrawer";
import { invalidateDatasetCatalogCache } from "../../services/datasetCatalog";
import type { AgentAttachment } from "../../services/agents";
import { commitAfterEachListener } from "../_support/commitAfterEachListener";

const BUILDER: AgentAttachment = {
  attachmentId: "dfb",
  coord: "agent.curio.dataflow-builder@1",
  target: { kind: "canvas" as const },
  sessionId: "s1",
  revision: 1,
  name: "Dataflow Builder",
  category: "canvas",
  hooks: ["canvas"],
  intent: null,
  intentEdited: false,
  title: null,
  titleEdited: false,
};

const NO_FACETS = { origin: { source_node: 0, computed: 0, imported: 0, hub: 0 }, format: {} };

const realFetch = global.fetch;
let undo: Array<() => void> = [];

beforeEach(() => {
  undo = [commitAfterEachListener(window), commitAfterEachListener(document)];
  invalidateDatasetCatalogCache();
  // The catalog's routes: no dataset, and no request from an editor.
  global.fetch = jest.fn(async (url: RequestInfo | URL) => {
    const path = String(url).replace(/^.*?(?=\/api\/)/, "");
    const body = path.startsWith("/api/datasets/catalog") ? { items: [], facets: NO_FACETS } : {};
    return { ok: true, status: 200, json: async () => body } as unknown as Response;
  }) as unknown as typeof fetch;
});

afterEach(() => {
  // Unmounted while the listeners still come off through the wrappers.
  cleanup();
  for (const restore of undo) restore();
  undo = [];
  global.fetch = realFetch;
});

/** The canvas's Data Catalog drawer, open. It closes as its provider closes
 *  it: mounted still, no longer presented. Its close is the same on every
 *  render, as the provider's is, so its listener keeps its place. */
function DataCatalog({ onClosed }: { onClosed: () => void }) {
  const [presented, setPresented] = useState(true);
  const close = useCallback(() => {
    onClosed();
    setPresented(false);
  }, [onClosed]);
  return <DatasetCatalogDrawer presented={presented} onRequestClose={close} onExitComplete={() => undefined} />;
}

const send = jest.fn().mockResolvedValue(undefined);

/** The chat, open, and over it the Data Catalog drawer once *drawer* is true. */
function page({ drawer, closeChat, closeDrawer }: { drawer: boolean; closeChat: () => void; closeDrawer: () => void }) {
  return (
    <MemoryRouter>
      <AgentChatPanel attachment={BUILDER} turns={[]} onSend={send} onClose={closeChat} />
      {drawer ? <DataCatalog onClosed={closeDrawer} /> : null}
    </MemoryRouter>
  );
}

const chat = () => screen.getByRole("dialog", { name: /^Chat with / });
const dataCatalog = () => screen.getByRole("dialog", { name: /^Data Catalog/ });
const openDrawers = () => Array.from(document.querySelectorAll("[data-curio-open-drawer]"));

/** The chat, then the Data Catalog drawer opened over it, its first read of
 *  the catalog landed. With *chatAgain*, the chat renders again after the
 *  drawer opened, with a new close, as the agents' provider gives it when its
 *  value changes: its listener is then added again, after the drawer's.
 *  Returns the chat's close in use and the drawer's. */
async function chatThenTheDataCatalog(chatAgain: boolean) {
  const closeDrawer = jest.fn();
  const firstClose = jest.fn();
  const { rerender } = render(page({ drawer: false, closeChat: firstClose, closeDrawer }));
  rerender(page({ drawer: true, closeChat: firstClose, closeDrawer }));
  await within(dataCatalog()).findByText("No datasets match the current filters.");
  if (!chatAgain) return { closeChat: firstClose, firstClose, closeDrawer };
  const closeChat = jest.fn();
  rerender(page({ drawer: true, closeChat, closeDrawer }));
  return { closeChat, firstClose, closeDrawer };
}

describe("Escape with the Data Catalog drawer open over the agents' chat", () => {
  test.each([
    // Nothing changed in the chat since the drawer opened: its listener,
    // added first, runs first. The dev check's order.
    ["the chat's listener runs first", false],
    // The chat rendered again with a new close: its listener now runs after
    // the drawer's, which answers the Escape first.
    ["the drawer's listener runs first", true],
  ])("closes the drawer alone, and the next Escape the chat, when %s", async (_order, chatAgain) => {
    const { closeChat, firstClose, closeDrawer } = await chatThenTheDataCatalog(chatAgain);
    expect(chat()).toBeInTheDocument();
    expect(openDrawers()).toEqual([dataCatalog()]);

    fireEvent.keyDown(dataCatalog(), { key: "Escape" });
    expect(closeDrawer).toHaveBeenCalledTimes(1);
    expect(openDrawers()).toEqual([]);
    expect(closeChat).not.toHaveBeenCalled();
    expect(firstClose).not.toHaveBeenCalled();
    expect(chat()).toBeInTheDocument();

    // The drawer gone, the chat is the top layer, and Escape closes it.
    fireEvent.keyDown(window, { key: "Escape" });
    expect(closeChat).toHaveBeenCalledTimes(1);
    expect(closeDrawer).toHaveBeenCalledTimes(1);
  });

  test("pinned, the drawer is no modal: Escape leaves it open, and the chat beside it keeps its key", async () => {
    const { closeChat, closeDrawer } = await chatThenTheDataCatalog(false);
    fireEvent.click(within(dataCatalog()).getByRole("button", { name: "Pin drawer open" }));
    await waitFor(() => expect(dataCatalog()).not.toHaveAttribute("aria-modal"));

    fireEvent.keyDown(window, { key: "Escape" });
    expect(closeDrawer).not.toHaveBeenCalled();
    expect(openDrawers()).toEqual([dataCatalog()]);
    expect(closeChat).toHaveBeenCalledTimes(1);
  });
});
