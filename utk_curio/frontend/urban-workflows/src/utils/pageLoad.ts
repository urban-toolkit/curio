/**
 * Page loads, as the browser makes them. In a module of its own so a test can
 * stand in for it: jsdom loads no page, and does not let its `window.location`
 * be replaced.
 */

/** Loads *href* as a plain link does; with *replace*, in the open page's place
 *  in the tab's history. */
export function loadPage(href: string, replace = false): void {
  if (replace) window.location.replace(href);
  else window.location.assign(href);
}

/** Loads the page's address again. */
export function reloadPage(): void {
  window.location.reload();
}
