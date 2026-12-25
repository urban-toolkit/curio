import Cookies from "js-cookie";
import { getEmbeddedDashboard } from "../standalone/dashboardPayload";
import { backendUrl } from "./backendUrl";
import { basePath } from "./basePath";
import { requestHeaders } from "./requestHeaders";

const BACKEND_URL = backendUrl();

// The app's base path names the cookie and scopes it, so two instances on one
// host (/app and /app-dev) keep separate sign-ins. At the root it is
// session_token.
function tokenCookie(): { name: string; path: string } {
  const base = basePath();
  return { name: `session_token${base.replace(/\//g, "_")}`, path: base || "/" };
}

/** Whether this page's sign-in is over, until the page makes another. */
let over = false;

/** On a hosted guest's own dashboard, that guest's sign-in: the browser's as the
 *  page first read it, or the one the page made since. */
let own: string | undefined;

/** The sign-in the browser holds now, if any. Its tabs share it, so another tab
 *  can change it while this page is open. */
export function browsersToken(): string | undefined {
  return Cookies.get(tokenCookie().name);
}

/**
 * The sign-in this page's requests carry, if any: the browser's, which its tabs
 * share. A dashboard served with its data sends none for as long as it is open
 * when it was asked for with none, or once its own is over. Another tab can
 * sign the visitor in as a hosted guest meanwhile, and that guest's runs belong
 * to a copy this page does not name. A hosted guest's own dashboard, of their
 * copy or of a new dataflow of theirs, sends the guest's sign-in until it is
 * over, whatever another tab signs in to meanwhile: no other opens it.
 */
export function getToken(): string | undefined {
  const served = getEmbeddedDashboard();
  if (served && (served.signed_out || over)) return undefined;
  if (!served?.hosted_guest) return browsersToken();
  own ??= browsersToken();
  return own;
}

export function setToken(token: string): void {
  const { name, path } = tokenCookie();
  Cookies.set(name, token, { path, expires: 30 });
  own = token;
  over = false;
}

/**
 * Ends this page's sign-in, and the browser's with it. A hosted guest's own
 * dashboard leaves in the browser a sign-in another tab has made since.
 */
export function clearToken(): void {
  const { name, path } = tokenCookie();
  if (!getEmbeddedDashboard()?.hosted_guest || browsersToken() === getToken()) Cookies.remove(name, { path });
  own = undefined;
  over = true;
}

/**
 * Whether a failed request says the session is over. The server answers a dead
 * session (no token, an unknown or expired one, a deleted account) with 401
 * and nothing else. An aborted request, a network failure or a server error
 * says nothing about the session.
 */
export function isUnauthorized(error: unknown): boolean {
  return (error as { status?: number } | null)?.status === 401;
}

/**
 * Whether a failed request may pass when it is sent again: it got no answer
 * (it could not connect, or the browser dropped it, as Chromium drops every
 * request in flight when the machine's network changes) or a server error (a
 * server restarting). Any other answer is the server's word on it.
 */
export function mayPassAgain(error: unknown): boolean {
  const status = (error as { status?: number } | null)?.status;
  return typeof status !== "number" || status >= 500;
}

/**
 * A request to the backend, signed in. *dataflow* is the one it names when it
 * is about a dataflow other than the page's, as a run of another dataflow is
 * (`requestHeaders`).
 */
export async function apiFetch<T = unknown>(
  path: string,
  opts: RequestInit = {},
  dataflow?: string | null,
): Promise<T> {
  const headers = requestHeaders(getToken(), {
    ...(opts.headers as Record<string, string>),
  }, dataflow);
  if (opts.body != null && !("Content-Type" in headers)) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(`${BACKEND_URL}${path}`, { ...opts, headers });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const err = new Error(body.error || `HTTP ${res.status}`);
    (err as any).status = res.status;
    (err as any).body = body;
    throw err;
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return res.json();
}

export interface AuthResponse {
  user: UserData;
  token: string;
}

export interface UserData {
  id: number;
  username: string;
  name: string;
  email: string | null;
  profile_image: string | null;
  type: string | null;
  is_guest: boolean;
  /** The Data source keys this account saved, by the secret id their sources
   * declare, each as `true`. A key itself never leaves the server. */
  has_source_keys?: Record<string, boolean>;
}

export interface PublicConfig {
  allow_guest_login: boolean;
  curio_no_auth: boolean;
  curio_no_project: boolean;
  skip_project_page: boolean;
  curio_env: string;
  shared_guest_username: string;
  collab_namespace: string;
  default_save_node_output: boolean;
}

export const authApi = {
  signup(data: {
    name: string;
    username: string;
    password: string;
    email?: string;
  }): Promise<AuthResponse> {
    return apiFetch("/api/auth/signup", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },

  signin(data: {
    identifier: string;
    password: string;
  }): Promise<AuthResponse> {
    return apiFetch("/api/auth/signin", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },

  signinGuest(): Promise<AuthResponse> {
    return apiFetch("/api/auth/signin/guest", { method: "POST" });
  },

  signinAutoGuest(): Promise<AuthResponse> {
    return apiFetch("/api/auth/signin/auto-guest", { method: "POST" });
  },

  signout(): Promise<void> {
    return apiFetch("/api/auth/signout", { method: "POST" });
  },

  /** End the sign-in *token*, which another has replaced in this browser: a
   *  guest's, whose work an account has now. */
  async signoutOf(token: string): Promise<void> {
    await fetch(`${BACKEND_URL}/api/auth/signout`, { method: "POST", headers: requestHeaders(token) });
  },

  getMe(): Promise<UserData> {
    return apiFetch("/api/auth/me");
  },

  /** Profile fields, and Data source keys by secret id (an API Settings row's
   *  `slot`): an empty string removes one, and a key left out stays. */
  patchMe(data: {
    name?: string;
    email?: string;
    type?: string;
    source_keys?: Record<string, string>;
  }): Promise<UserData> {
    return apiFetch("/api/auth/me", {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },

  getPublicConfig(): Promise<PublicConfig> {
    return apiFetch("/api/config/public");
  },
};
