/**
 * Loads *href* as the browser does for a plain link; with *replace*, in the
 * open page's place in the tab's history. In a module of its own so a test can
 * stand in for it: jsdom loads no page, and does not let its `window.location`
 * be replaced.
 */
export function loadPage(href: string, replace = false): void {
  if (replace) window.location.replace(href);
  else window.location.assign(href);
}
