/** Use the active Curio server and account to read local package assets. */
interface PackageServices {
  backendUrl?: string;
  requestHeaders?: () => Record<string, string>;
  getAuthToken?: () => string | null;
}
const services = () => (window as Window & {curio?: PackageServices}).curio;
const loopback = (url: URL) => ['http:', 'https:'].includes(url.protocol)
  && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) && !url.username && !url.password;

/** A local canvas can still be configured to use a remote backend. */
export function localBackendUrl(): string | undefined {
  try {
    const page = new URL(window.location.href);
    const backend = new URL(services()?.backendUrl || page.origin, document.baseURI);
    if (loopback(page) && loopback(backend)) return backend.href.replace(/\/+$/, '');
  } catch {
    return undefined;
  }
}

export function backendUrl(): string {
  const url = localBackendUrl();
  if (!url) throw Error('The review needs a local Curio page and backend.');
  return url;
}
export function authHeaders(): Record<string,string> {
  // Route the request to the process that owns this dataflow on current hosts.
  const host = services();
  if (host?.requestHeaders) return host.requestHeaders();
  const token = host?.getAuthToken?.();
  return token ? {Authorization: 'Bearer ' + token} : {};
}
