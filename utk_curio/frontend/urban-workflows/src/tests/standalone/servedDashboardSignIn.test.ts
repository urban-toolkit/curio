/**
 * The sign-in the requests of a dashboard served with its data carry.
 *
 * A browser's tabs share one sign-in, a cookie, so another tab can change it
 * while the dashboard is open: the canvas of the same example signs a visitor
 * in as a hosted guest, and the sign-in page to an account. A page asked for
 * with no sign-in, or whose own is over, names no guest's copy, so it goes on
 * sending none. A page served to a hosted guest names that guest's copy, so it
 * goes on sending the guest's. Every other page sends the browser's.
 */
import { resetEmbeddedDashboardForTests } from "../../standalone/dashboardPayload";
import { apiFetch, clearToken, getToken, setToken } from "../../utils/authApi";

const PAYLOAD_ID = "curio-dashboard-payload";
const RUNS = "/api/projects/11111111-2222-3333-4444-555555555555/dashboard/runs";

/**
 * The page as the page server served it, asked for with no sign-in when
 * *signedOut*, with whatever else its data says.
 */
function serve(signedOut: boolean, more: Record<string, unknown> = {}) {
  const element = document.createElement("script");
  element.id = PAYLOAD_ID;
  element.type = "application/json";
  element.textContent = JSON.stringify({ meta: {}, spec: {}, outputs: {}, signed_out: signedOut, ...more });
  document.body.appendChild(element);
  resetEmbeddedDashboardForTests();
}

/** Another tab of the browser signs in: the cookie changes, and tells this page nothing. */
function anotherTabSignsIn() {
  document.cookie = "session_token=made-in-another-tab; path=/";
}

/** The sign-in a run the page starts is sent with, if any. */
async function signInOfARun(): Promise<string | undefined> {
  let sent: string | undefined;
  global.fetch = jest.fn(async (_url: string, init: { headers: Record<string, string> }) => {
    sent = init.headers.Authorization;
    return { ok: true, status: 200, json: async () => ({}) };
  }) as unknown as typeof fetch;
  await apiFetch(RUNS, { method: "POST", body: "{}" });
  expect(global.fetch).toHaveBeenCalledTimes(1);
  return sent;
}

const originalFetch = global.fetch;

afterEach(() => {
  global.fetch = originalFetch;
  document.getElementById(PAYLOAD_ID)?.remove();
  resetEmbeddedDashboardForTests();
  // A page with no data of its own takes the cookie away, whichever tab made it.
  clearToken();
});

test("a dashboard asked for with no sign-in sends none, after another tab signs in too", async () => {
  serve(true);
  expect(await signInOfARun()).toBeUndefined();

  anotherTabSignsIn();

  expect(await signInOfARun()).toBeUndefined();
});

test("a dashboard asked for with a sign-in sends it until it is over, then none, after another tab signs in too", async () => {
  setToken("a-visitors");
  serve(false);
  expect(await signInOfARun()).toBe("Bearer a-visitors");

  clearToken();
  anotherTabSignsIn();

  expect(await signInOfARun()).toBeUndefined();
});

test("a hosted guest's dashboard goes on sending the guest's sign-in after another tab signs in", async () => {
  setToken("a-guests");
  serve(false, { hosted_guest: true });
  expect(await signInOfARun()).toBe("Bearer a-guests");

  anotherTabSignsIn();

  expect(getToken()).toBe("a-guests");
  expect(await signInOfARun()).toBe("Bearer a-guests");
});

test("a hosted guest's dashboard whose sign-in is over leaves the one another tab made since, and sends none", async () => {
  setToken("a-guests");
  serve(false, { hosted_guest: true });
  expect(await signInOfARun()).toBe("Bearer a-guests");

  anotherTabSignsIn();
  clearToken();

  expect(document.cookie).toContain("session_token=made-in-another-tab");
  expect(await signInOfARun()).toBeUndefined();
});

test("a hosted guest's dashboard whose sign-in is over takes it out of the browser, which still holds it", async () => {
  setToken("a-guests");
  serve(false, { hosted_guest: true });
  expect(await signInOfARun()).toBe("Bearer a-guests");

  clearToken();

  expect(document.cookie).not.toContain("session_token");
  expect(await signInOfARun()).toBeUndefined();
});

test("a hosted guest's dashboard keeps the sign-in it found in the browser as it opened", () => {
  document.cookie = "session_token=a-guests; path=/";
  serve(false, { hosted_guest: true });
  // Its own load of the page's modules, which has made no sign-in.
  jest.isolateModules(() => {
    const page: typeof import("../../utils/authApi") = require("../../utils/authApi");
    expect(page.getToken()).toBe("a-guests");

    anotherTabSignsIn();

    expect(page.getToken()).toBe("a-guests");
  });
});

test("a hosted guest's dashboard sends the sign-in it makes itself, once it has made one", () => {
  setToken("a-guests");
  serve(false, { hosted_guest: true });
  expect(getToken()).toBe("a-guests");

  setToken("made-in-this-page");
  anotherTabSignsIn();

  expect(getToken()).toBe("made-in-this-page");
});

test("an account's dashboard sends the browser's, whichever tab made it", async () => {
  setToken("an-accounts");
  serve(false, { hosted_guest: false });
  expect(await signInOfARun()).toBe("Bearer an-accounts");

  anotherTabSignsIn();

  expect(await signInOfARun()).toBe("Bearer made-in-another-tab");
});

test("a page that reads its data from the server sends the browser's, whichever tab made it", async () => {
  clearToken();
  expect(await signInOfARun()).toBeUndefined();

  anotherTabSignsIn();

  expect(await signInOfARun()).toBe("Bearer made-in-another-tab");
});
