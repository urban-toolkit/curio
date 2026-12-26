/** Runs *then* once the page is idle, or after two seconds in Safari, which does not say when. */
export function whenIdle(then: () => void): void {
  if ("requestIdleCallback" in window) window.requestIdleCallback(then);
  else setTimeout(then, 2_000);
}
