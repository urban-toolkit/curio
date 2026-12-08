/**
 * A notebook's import on the Projects page (`handleNotebookImport`) makes a
 * dataflow, which gets the datasets the account adds to all its dataflows.
 * Where the files of one could not be copied, the dataflow is made without
 * it, and the create's answer says why (`files_not_copied`): a warning toast
 * gives those words, as Duplicate's does (projectsListDuplicate.test.tsx).
 * An import that copied everything shows no toast and lists the dataflow, as
 * before. The harness is projectsListDuplicate.test.tsx's.
 */
import React from "react";
import { render, act, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const mockList = jest.fn();
const mockCreate = jest.fn();
const mockShowToast = jest.fn();
const mockNotebookToTrill = jest.fn();
const ACCOUNT = { name: "Ana", is_guest: false };

function mockSignedIn() {
  return { user: ACCOUNT, signout: jest.fn(), enableUserAuth: true };
}

jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => mockSignedIn(),
}));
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
    duplicate: jest.fn(),
    delete: jest.fn(),
    create: (...args: unknown[]) => mockCreate(...args),
  },
}));
jest.mock("../../NotebookConvertor", () => ({
  notebookToTrill: (...args: unknown[]) => mockNotebookToTrill(...args),
}));
jest.mock("../../components/DataflowThumbnail", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/VersionBadge", () => ({ __esModule: true, default: () => null }));

import ProjectsList from "../../pages/projects/ProjectsList";

const NOT_COPIED = "The files of Street trees could not be copied: No space left on device.";

/** The toasts shown in *variant*, by their words. */
function toasts(variant: string): unknown[] {
  return mockShowToast.mock.calls.filter(([, shown]) => shown === variant).map(([words]) => words);
}

/** Open the Projects page and import the notebook `Analysis.ipynb` through its file input. */
async function importANotebook() {
  let utils: ReturnType<typeof render>;
  await act(async () => {
    utils = render(
      <MemoryRouter initialEntries={["/projects"]}>
        <ProjectsList />
      </MemoryRouter>,
    );
  });
  const input = utils!.container.querySelector('input[accept=".ipynb"]') as HTMLInputElement;
  const notebook = new File([JSON.stringify({ cells: [], nbformat: 4 })], "Analysis.ipynb", {
    type: "application/json",
  });
  await act(async () => {
    fireEvent.change(input, { target: { files: [notebook] } });
  });
  await waitFor(() => expect(mockList).toHaveBeenCalledTimes(2));
}

let errorSpy: jest.SpyInstance;

beforeEach(() => {
  mockList.mockReset();
  mockList.mockResolvedValue([]);
  mockCreate.mockReset();
  mockShowToast.mockReset();
  mockNotebookToTrill.mockReset();
  mockNotebookToTrill.mockResolvedValue({ dataflow: { nodes: [], edges: [] } });
  errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  errorSpy.mockRestore();
});

test("an import whose datasets' files could not be copied says why in a warning toast", async () => {
  mockCreate.mockResolvedValue({ id: "made", name: "Analysis", files_not_copied: NOT_COPIED });

  await importANotebook();

  expect(mockCreate.mock.calls[0][0].name).toBe("Analysis");
  expect(toasts("warning")).toEqual([`Imported "Analysis". ${NOT_COPIED}`]);
  expect(toasts("error")).toEqual([]);
});

test("an import that copied everything shows no toast and lists the dataflow, as before", async () => {
  mockCreate.mockResolvedValue({ id: "made", name: "Analysis" });

  await importANotebook();

  expect(mockCreate).toHaveBeenCalledTimes(1);
  expect(mockShowToast).not.toHaveBeenCalled();
});
