/**
 * A Simple View card reads a collection's files through the dataflow of the
 * canvas: the owner's canvas the dataflow it saves, an invited editor's and a
 * watcher's the dataflow their route opened (`useAgentsDataflowId`,
 * `openDataflowId`). The backend then serves whoever opens the dataflow the
 * files of a collection it lists, from its owner's store, where with no
 * dataflow it answers 404: the card's thumbnail, and the signed link its Play
 * asks for.
 *
 * The test draws the same collection row on three canvases of alice's
 * dataflow, hers, an editor's and a watcher's, and on one never saved, and
 * compares what each asked.
 */
import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";

jest.mock("reactflow", () => ({ useEdges: () => [{ source: "up", target: "sv-1" }] }));
jest.mock("../../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
let mockFlow: Record<string, unknown> = {};
jest.mock("../../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    workflowNameRef: { current: "wf" },
    updateDataNode: jest.fn(),
    projectId: null,
    viewerMode: "owner",
    ...mockFlow,
  }),
}));
// The tab's role in the dataflow's room.
let mockRole: string | null = null;
jest.mock("../../../providers/CollaborationProvider", () => ({
  useCollab: () => ({
    connected: false,
    users: [],
    lockedNodes: {},
    role: mockRole,
    onRemote: () => () => undefined,
  }),
}));
jest.mock("../../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock("../../../services/api", () => ({ fetchData: jest.fn() }));
jest.mock("../../../utils/backendUrl", () => ({ backendUrl: () => "http://backend.test" }));
const mockApiFetch = jest.fn();
jest.mock("../../../utils/authApi", () => ({
  getToken: () => "tok-123",
  apiFetch: (...args: unknown[]) => mockApiFetch(...args),
}));

import { useSimpleVisBehavior } from "../../../adapters/node/simpleVisBehavior";
import { clearCurrentProject, setCurrentProject } from "../../../registry/projectPackagesStore";
import { setOpenDataflow } from "../../../services/dataflowReads";

const ALICES = "alices-dataflow";
const SURVEY = "imported.xsurvey";
const CLIP = "b".repeat(16);
const THUMBNAIL = `/api/datasets/${SURVEY}/media/${CLIP}?variant=thumb`;
const LINK = `/api/datasets/${SURVEY}/media/${CLIP}/link`;

/** A row of alice's survey collection, as `curio_load_collection` gives it. */
const COLLECTION_ROWS = {
  dataType: "dataframe",
  data: {
    name: { 0: "clip_01.mp4" },
    kind: { 0: "video" },
    dataset_id: { 0: SURVEY },
    file_id: { 0: CLIP },
    thumbnail: { 0: THUMBNAIL },
  },
};

const nodeState = { setOutput: jest.fn() } as any;

function SimpleView({ input = COLLECTION_ROWS }: { input?: unknown }) {
  const { contentComponent } = useSimpleVisBehavior(
    {
      nodeId: "sv-1",
      input,
      outputCallback: jest.fn(),
      interactionsCallback: jest.fn(),
    } as any,
    nodeState,
  );
  return <>{contentComponent}</>;
}

type Canvas = "owner" | "editor" | "watcher" | "unsaved";

/** Three tabs on alice's dataflow, each opened from its route, and one on a
 *  canvas never saved, which opened none. Only hers saves it, so only hers has
 *  the flow state's `projectId`. */
const CANVASES: Record<Canvas, { flow: Record<string, unknown>; role: string | null; opened: string | null }> = {
  owner: { flow: { projectId: ALICES, viewerMode: "owner" }, role: "owner", opened: ALICES },
  editor: { flow: { projectId: null, viewerMode: "shared" }, role: "editor", opened: ALICES },
  watcher: { flow: { projectId: null, viewerMode: "shared" }, role: "watcher", opened: ALICES },
  unsaved: { flow: { projectId: null, viewerMode: "owner" }, role: null, opened: null },
};

/** The tab *canvas*, with what `ProjectLoader` keeps of the dataflow it opened. */
function open(canvas: Canvas): void {
  const { flow, role, opened } = CANVASES[canvas];
  mockFlow = flow;
  mockRole = role;
  setOpenDataflow(opened);
  if (opened) setCurrentProject(opened, []);
  else clearCurrentProject();
}

let fetched: string[] = [];

beforeEach(() => {
  fetched = [];
  (global as any).fetch = jest.fn((url: string) => {
    fetched.push(String(url).replace("http://backend.test", ""));
    return Promise.resolve({ ok: true, blob: () => Promise.resolve(new Blob()) });
  });
  (global as any).URL.createObjectURL = jest.fn(() => "blob:stub");
  (global as any).URL.revokeObjectURL = jest.fn();
  mockApiFetch.mockReset();
  mockApiFetch.mockResolvedValue({ url: "/api/media/signed-token" });
});

afterEach(() => {
  setOpenDataflow(null);
  clearCurrentProject();
  mockFlow = {};
  mockRole = null;
});

test("a collection's thumbnail and Play read through the dataflow on every canvas that opened it, and through none on one never saved", async () => {
  const seen = {} as Record<Canvas, { thumbnail: string[]; link: string[] }>;
  for (const canvas of Object.keys(CANVASES) as Canvas[]) {
    open(canvas);
    fetched = [];
    mockApiFetch.mockClear();
    let view!: ReturnType<typeof render>;
    await act(async () => {
      view = render(<SimpleView />);
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Play clip_01.mp4" }));
    });
    seen[canvas] = {
      thumbnail: Array.from(new Set(fetched)),
      link: Array.from(new Set(mockApiFetch.mock.calls.map(([path]) => String(path)))),
    };
    view.unmount();
  }

  expect(seen).toEqual({
    owner: {
      thumbnail: [`${THUMBNAIL}&dataflowId=${ALICES}`],
      link: [`${LINK}?dataflowId=${ALICES}`],
    },
    editor: {
      thumbnail: [`${THUMBNAIL}&dataflowId=${ALICES}`],
      link: [`${LINK}?dataflowId=${ALICES}`],
    },
    watcher: {
      thumbnail: [`${THUMBNAIL}&dataflowId=${ALICES}`],
      link: [`${LINK}?dataflowId=${ALICES}`],
    },
    unsaved: { thumbnail: [THUMBNAIL], link: [LINK] },
  });
});

/** Another clip of alice's survey, and its thumbnail's URL. */
const OTHER_CLIP = "c".repeat(16);
const OTHER_THUMBNAIL = `/api/datasets/${SURVEY}/media/${OTHER_CLIP}?variant=thumb`;

/** A dataflow other than the canvas's, which a row's URL names. */
const BOBS = "bobs-dataflow";

/** Two rows of alice's survey whose thumbnails' URLs each name bob's dataflow. */
const ROWS_NAMING_A_DATAFLOW = {
  dataType: "dataframe",
  data: {
    name: { 0: "clip_01.mp4", 1: "clip_02.mp4" },
    kind: { 0: "video", 1: "video" },
    dataset_id: { 0: SURVEY, 1: SURVEY },
    file_id: { 0: CLIP, 1: OTHER_CLIP },
    thumbnail: { 0: `${THUMBNAIL}&dataflowId=${BOBS}`, 1: `${OTHER_THUMBNAIL}&dataflow%49d=${BOBS}` },
  },
};

test("a row's thumbnail is read through the canvas's dataflow, whatever dataflow its URL names, and through none on one never saved", async () => {
  const seen = {} as Record<Canvas, string[]>;
  for (const canvas of Object.keys(CANVASES) as Canvas[]) {
    open(canvas);
    fetched = [];
    let view!: ReturnType<typeof render>;
    await act(async () => {
      view = render(<SimpleView input={ROWS_NAMING_A_DATAFLOW} />);
    });
    seen[canvas] = Array.from(new Set(fetched)).sort();
    view.unmount();
  }

  expect(seen).toEqual({
    owner: [`${THUMBNAIL}&dataflowId=${ALICES}`, `${OTHER_THUMBNAIL}&dataflowId=${ALICES}`],
    editor: [`${THUMBNAIL}&dataflowId=${ALICES}`, `${OTHER_THUMBNAIL}&dataflowId=${ALICES}`],
    watcher: [`${THUMBNAIL}&dataflowId=${ALICES}`, `${OTHER_THUMBNAIL}&dataflowId=${ALICES}`],
    unsaved: [THUMBNAIL, OTHER_THUMBNAIL],
  });
});
