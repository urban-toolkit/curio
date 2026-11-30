/**
 * The canvas title's categories are asked again once the server has this
 * tab's changes (`providers/flow/useCategoriesRefresh.ts`), and asked again
 * later while it does not. A tab whose change the server refused for good
 * (`DataflowDocProvider.refused`) waits for nothing: no answer keeps its
 * changes, so it sets no timer to ask again, where it once asked every
 * 3 seconds until the page reloaded. A tab that waits for the server still
 * asks again later.
 */
import * as Y from "yjs";
import { act, renderHook } from "@testing-library/react";

jest.mock("../../api/projectsApi", () => ({
    projectsApi: { categories: jest.fn() },
}));

import { projectsApi } from "../../api/projectsApi";
import { CATEGORIES_QUIET_MS, useCategoriesRefresh } from "../../providers/flow/useCategoriesRefresh";
import type { DataflowDocProvider } from "../../providers/collab/docProvider";

/** The doc a canvas is bound to, as the refresh reads it: never kept now. */
function unkeptDoc(refused: boolean) {
    const doc = new Y.Doc();
    const provider = {
        doc,
        projectId: "5b0d7e21-3c4a-4f8e-9a6b-1d2c3e4f5a6b",
        refused,
        whenKept: jest.fn(() => Promise.resolve(false)),
    };
    return { doc, provider };
}

/** A minute of quiet, a step of the refresh's wait at a time. */
async function aMinuteOfQuiet() {
    for (let step = 0; step < 20; step++) {
        await act(async () => {
            jest.advanceTimersByTime(CATEGORIES_QUIET_MS);
            await Promise.resolve();
        });
    }
}

beforeEach(() => {
    jest.useFakeTimers();
    (projectsApi.categories as jest.Mock).mockReset();
});

afterEach(() => {
    jest.useRealTimers();
});

test("a tab whose change the server refused for good asks once after a change, and sets no timer to ask again", async () => {
    const { doc, provider } = unkeptDoc(true);
    renderHook(() => useCategoriesRefresh({
        provider: provider as unknown as DataflowDocProvider,
        taken: () => 0,
        take: jest.fn(),
    }));

    act(() => { doc.getMap("dataflow").set("name", JSON.stringify("Renamed")); });
    await aMinuteOfQuiet();

    expect(provider.whenKept).toHaveBeenCalledTimes(1);
    expect(projectsApi.categories).not.toHaveBeenCalled();
    expect(jest.getTimerCount()).toBe(0);
});

test("a tab whose changes wait for the server asks again later, as before", async () => {
    const { doc, provider } = unkeptDoc(false);
    renderHook(() => useCategoriesRefresh({
        provider: provider as unknown as DataflowDocProvider,
        taken: () => 0,
        take: jest.fn(),
    }));

    act(() => { doc.getMap("dataflow").set("name", JSON.stringify("Renamed")); });
    await aMinuteOfQuiet();

    expect(provider.whenKept.mock.calls.length).toBeGreaterThan(1);
    expect(projectsApi.categories).not.toHaveBeenCalled();
});
