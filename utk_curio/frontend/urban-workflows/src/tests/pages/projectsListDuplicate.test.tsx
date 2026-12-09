/**
 * An account's Duplicate on the Projects page (`handleDuplicate`). When the
 * copy's answer says the files of its outputs could not be copied
 * (`files_not_copied`), the copy is made without them and the toast says why,
 * as a warning, as Save a copy's does (upMenuSaveCopy.test.tsx). A refused
 * Duplicate says why in an error toast. A Duplicate that copies everything
 * shows no toast and lists the copy, as before. The harness is
 * projectsKeptForTheVisit.test.tsx's.
 */
import React from "react";
import { render, act, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const mockList = jest.fn();
const mockDuplicate = jest.fn();
const mockShowToast = jest.fn();
const ACCOUNT = { name: "Ana", is_guest: false };

function mockSignedIn() {
  return { user: ACCOUNT, signout: jest.fn(), enableUserAuth: true };
}

jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => mockSignedIn(),
}));
// What `useHostedGuest` reads: the same user, so the page knows an account
// as the app does.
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

const NOT_COPIED = "The files of Street trees could not be copied: No space left on device.";
const REFUSED = "This dataflow could not be duplicated.";

function row(id: string, name: string) {
  return {
    id,
    name,
    slug: id,
    description: null,
    thumbnail_accent: "peach",
    spec_revision: 2,
    last_opened_at: null,
    created_at: "2026-11-06T10:00:00Z",
    updated_at: "2026-11-06T11:00:00Z",
    graph_preview: null,
    categories: { source: null, auto: { tags: [], data_type: [] }, hand: {} },
  };
}

/** The toasts shown in *variant*, by their words. */
function toasts(variant: string): unknown[] {
  return mockShowToast.mock.calls.filter(([, shown]) => shown === variant).map(([words]) => words);
}

/** Open the Projects page, whose drawer opens on its first card, and Duplicate that dataflow from the drawer. */
async function duplicateTheFirstDataflow() {
  let utils: ReturnType<typeof render>;
  await act(async () => {
    utils = render(
      <MemoryRouter initialEntries={["/projects"]}>
        <ProjectsList />
      </MemoryRouter>,
    );
  });
  await act(async () => {
    fireEvent.click(utils!.getByRole("button", { name: "Duplicate" }));
  });
}

let errorSpy: jest.SpyInstance;

beforeEach(() => {
  mockList.mockReset();
  mockList.mockResolvedValue([row("trees", "Street trees")]);
  mockDuplicate.mockReset();
  mockShowToast.mockReset();
  errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  errorSpy.mockRestore();
});

test("a copy whose outputs' files could not be copied says so in the toast, as a warning", async () => {
  mockDuplicate.mockResolvedValue({ id: "copy", files_not_copied: NOT_COPIED });

  await duplicateTheFirstDataflow();

  expect(mockDuplicate).toHaveBeenCalledWith("trees");
  expect(toasts("warning")).toEqual([`Duplicated "Street trees". ${NOT_COPIED}`]);
  expect(toasts("error")).toEqual([]);
  // The copy is made all the same, so the list is read again to show it.
  expect(mockList).toHaveBeenCalledTimes(2);
});

test("a refused Duplicate says why in an error toast", async () => {
  mockDuplicate.mockRejectedValue(new Error(REFUSED));

  await duplicateTheFirstDataflow();

  expect(toasts("error")).toEqual([REFUSED]);
  expect(toasts("warning")).toEqual([]);
  expect(mockList).toHaveBeenCalledTimes(1);
});

test("a Duplicate that copies everything shows no toast and lists the copy, as before", async () => {
  mockDuplicate.mockResolvedValue({ id: "copy" });

  await duplicateTheFirstDataflow();

  expect(mockDuplicate).toHaveBeenCalledWith("trees");
  expect(mockShowToast).not.toHaveBeenCalled();
  expect(mockList).toHaveBeenCalledTimes(2);
});
