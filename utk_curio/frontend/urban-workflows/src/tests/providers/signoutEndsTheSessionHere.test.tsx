/**
 * Sign out ends the session in this browser even when its request fails: an
 * expired session answers it with 401, and a request that could not connect
 * gets no answer at all. Either way the token and the user go, and the call
 * resolves, so its caller goes on (the header's Sign out opens the sign-in
 * page once it returns). Before, a failed request kept both, and the sign-in
 * page the header opened still had someone signed in.
 *
 * Drives the real `apiFetch` and the real session cookie; only `fetch` is
 * scripted.
 */
import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import Cookies from "js-cookie";

jest.mock("../../registry/packageRegistryBootstrap", () => ({
  refreshPackageRegistry: jest.fn(() => Promise.resolve()),
}));

import UserProvider, { useUserContext } from "../../providers/UserProvider";

const COOKIE = "session_token";
const ALICE = { id: 7, username: "alice", name: "Alice", email: null, profile_image: null, type: null, is_guest: false };

const answer = (status: number, body: unknown = {}) =>
  Promise.resolve({ ok: status >= 200 && status < 300, status, json: () => Promise.resolve(body) });

let mockRoutes: Record<string, () => Promise<unknown>> = {};
const mockFetch = jest.fn((url: string) => {
  const path = Object.keys(mockRoutes).find((p) => String(url).endsWith(p));
  return path ? mockRoutes[path]() : Promise.reject(new TypeError(`unrouted ${url}`));
});

/** Who is signed in, and a Sign out that says whether the call returned, as
 * the header's goes on to the sign-in page, or threw. */
const Page = () => {
  const { user, signout } = useUserContext();
  const [after, setAfter] = React.useState("");
  return (
    <>
      <p data-testid="who">{user ? user.username : "signed out"}</p>
      <button
        type="button"
        onClick={() => signout().then(() => setAfter("returned"), () => setAfter("threw"))}
      >
        Sign out
      </button>
      <p data-testid="after">{after}</p>
    </>
  );
};

beforeEach(() => {
  (global as any).fetch = mockFetch;
  mockFetch.mockClear();
  Cookies.set(COOKIE, "live-token");
  mockRoutes = {
    "/api/config/public": () =>
      answer(200, { curio_no_auth: false, allow_guest_login: true, shared_guest_username: "guest_shared" }),
    "/api/auth/me": () => answer(200, ALICE),
  };
});

afterEach(() => Cookies.remove(COOKIE));

it.each([
  ["the server says the session is already over", () => answer(401, { error: "Authorization required." })],
  ["its request could not connect", () => Promise.reject(new TypeError("Failed to fetch"))],
])("signs out here when %s", async (_case, signoutAnswer) => {
  mockRoutes["/api/auth/signout"] = signoutAnswer;
  render(
    <UserProvider>
      <Page />
    </UserProvider>,
  );
  await waitFor(() => expect(screen.getByTestId("who").textContent).toBe("alice"));

  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));

  await waitFor(() => expect(screen.getByTestId("after").textContent).not.toBe(""));
  expect(screen.getByTestId("after").textContent).toBe("returned");
  expect(screen.getByTestId("who").textContent).toBe("signed out");
  expect(Cookies.get(COOKIE)).toBeUndefined();
  expect(mockFetch.mock.calls.some(([url]) => String(url).endsWith("/api/auth/signout"))).toBe(true);
});
