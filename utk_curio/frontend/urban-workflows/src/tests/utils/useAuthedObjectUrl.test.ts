import { renderHook, waitFor } from "@testing-library/react";

/**
 * Every page reads a picture of the server's through this hook, with the
 * sign-in. For a photo's map tile that is not on the server, the answer is the
 * address its service gives it at: the hook asks for it there, with nothing of
 * the sign-in, and takes what comes only when it is a picture.
 */

jest.mock("../../utils/authApi", () => ({ getToken: () => "tok" }));
jest.mock("../../utils/backendUrl", () => ({ backendUrl: () => "http://backend.test" }));

import { useAuthedObjectUrl } from "../../utils/useAuthedObjectUrl";

const DATAFLOW = "11111111-2222-4333-8444-555555555555";
const PATH = "/api/datasets/imported.x1/media/130020d80002f930?variant=thumb";
const ADDRESS = "https://tiles.example.org/19/194864/134528";
const TOLD = new Blob([JSON.stringify({ address: ADDRESS })], { type: "application/json" });
const PICTURE = new Blob(["a tile"], { type: "image/jpeg" });

const answer = (blob: Blob, status = 200) => ({ ok: status < 400, status, blob: async () => blob });

const real = { fetch: global.fetch, create: URL.createObjectURL, revoke: URL.revokeObjectURL };
let fetchMock: jest.Mock;

beforeEach(() => {
  window.history.replaceState(null, "", `/dataflow/${DATAFLOW}`);
  fetchMock = jest.fn().mockResolvedValueOnce(answer(TOLD));
  global.fetch = fetchMock as unknown as typeof fetch;
  URL.createObjectURL = jest.fn(() => "blob:picture");
  URL.revokeObjectURL = jest.fn();
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
  global.fetch = real.fetch;
  URL.createObjectURL = real.create;
  URL.revokeObjectURL = real.revoke;
});

test("a map tile that is not here is asked of its service, with nothing of the sign-in", async () => {
  fetchMock.mockResolvedValueOnce(answer(PICTURE));

  const { result } = renderHook(() => useAuthedObjectUrl(PATH));

  await waitFor(() => expect(result.current).toEqual({ url: "blob:picture", failed: false }));
  const signal = expect.any(AbortSignal);
  expect(fetchMock.mock.calls).toStrictEqual([
    [`http://backend.test${PATH}`, { headers: { Authorization: "Bearer tok", "X-Curio-Dataflow": DATAFLOW }, signal }],
    [ADDRESS, { signal }],
  ]);
  expect(URL.createObjectURL).toHaveBeenCalledWith(PICTURE);
});

test.each([
  ["a web page sent with a 200", answer(new Blob(["<html>"], { type: "text/html" }))],
  ["a refusal", answer(PICTURE, 403)],
])("%s from the service is a picture that failed", async (_what, sent) => {
  fetchMock.mockResolvedValueOnce(sent);

  const { result } = renderHook(() => useAuthedObjectUrl(PATH));

  await waitFor(() => expect(result.current).toEqual({ url: null, failed: true }));
  expect(URL.createObjectURL).not.toHaveBeenCalled();
});

test("a picture no longer shown ends the request to the service too", async () => {
  fetchMock.mockReturnValueOnce(new Promise(() => {}));
  const { unmount } = renderHook(() => useAuthedObjectUrl(PATH));
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  const { signal } = fetchMock.mock.calls[1][1];
  expect(signal.aborted).toBe(false);

  unmount();

  expect(signal.aborted).toBe(true);
});
