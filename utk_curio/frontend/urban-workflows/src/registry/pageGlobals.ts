/**
 * `window.curio` as every page has it: where the backend is, what a request to
 * it carries, and a refresh of the installed packages. The canvas and the
 * dashboard add to it what a package's node needs (`index.ts`).
 */
import { getToken } from '../utils/authApi';
import { backendUrl } from '../utils/backendUrl';
import { requestHeaders } from '../utils/requestHeaders';
import { refreshPackageRegistry } from './packageRegistryBootstrap';

if (typeof window !== 'undefined') {
  const w = window as any;
  w.curio = {
    ...(w.curio ?? {}),
    // ``backendUrl`` is the runtime resolution of the host's ``BACKEND_URL``
    // env var. Packages should read this instead of inlining the env var at
    // their own build time: that bakes the URL into the published catalog
    // bundle, and breaks any deployment that doesn't match the build host.
    //
    // A getter, like getAuthToken below: resolved on every read, so a
    // package bundle sees the runtime value, never a string captured at load.
    get backendUrl() {
      return backendUrl();
    },
    // A getter, not a value: a package bundle evaluates once, and a string
    // captured then would outlast the sign-in it came from. Packages whose
    // backend needs to know WHO is calling (for the caller's own keys) send
    // this as a Bearer header.
    getAuthToken: () => getToken(),
    // The headers every request of the page sends, for a package's own call
    // to the backend: the sign-in, and the dataflow the page shows, by which a
    // start of several backend processes sends the call to its process.
    requestHeaders: () => requestHeaders(getToken()),
    refreshPackageRegistry,
  };
}
