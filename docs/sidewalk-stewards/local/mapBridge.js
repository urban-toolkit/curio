// These aliases resolve to the exact modules loaded by the native canvas.
// A separate behavior bundle would have a different, empty map registry.
import { editMap, editMapLayerId, onMapSession, toMercator } from "@stewards/map-bus";
import { backendUrl } from "@stewards/backend-url";

function loopback(url) {
  return (url.protocol === "http:" || url.protocol === "https:") &&
    ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
}

function localPage() {
  if (window !== window.top || !loopback(window.location)) return false;
  try {
    return loopback(new URL(backendUrl(), document.baseURI));
  } catch {
    return false;
  }
}

if (localPage() && !("curioRecifeLiveMap" in window)) {
  // Compatibility name from the original packages. Consumers may change the
  // returned live map. No editor callbacks or session writers are exported.
  Object.defineProperty(window, "curioRecifeLiveMap", {
    value: Object.freeze({ editMap, editMapLayerId, onMapSession, toMercator }),
  });
}
