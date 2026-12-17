import {useEffect, useRef} from 'react';

const clickableClass = 'typology-pcp-heading';

export const pcpHeadingStyles = `
  .typology-pcp-heading { cursor: pointer; }
  .typology-pcp-heading:hover, .typology-pcp-heading[aria-pressed="true"] {
    fill: var(--curio-focus-ring, #2454a6) !important; text-decoration: underline !important;
  }
  .typology-pcp-heading:focus-visible { outline: 2px solid var(--curio-focus-ring, #2454a6); outline-offset: 2px; }
`;

/** Add click and keyboard selection to the headings of the linked native plot. */
export function useReviewPcpHeadings(nodeId: string | undefined, titles: ReadonlySet<string>, selected: string | undefined,
  onSelect: (title: string) => void) {
  const choose = useRef(onSelect);
  choose.current = onSelect;
  useEffect(() => {
    if (!nodeId || titles.size === 0) return;
    const host = document.getElementById(nodeId + 'resizable');
    if (!host) return;
    const selector = '.autkAxisLabels .axis-label';
    const controls = new Set<SVGTextElement>();

    const decorate = () => {
      for (const tick of controls) if (!host.contains(tick)) controls.delete(tick);
      for (const text of host.querySelectorAll<SVGTextElement>(selector)) {
        const title = text.textContent ?? '';
        if (!titles.has(title)) continue;
        text.classList.add(clickableClass);
        text.setAttribute('role', 'button');
        text.setAttribute('tabindex', '0');
        text.setAttribute('aria-pressed', String(title === selected));
        controls.add(text);
      }
    };
    function activate(event: MouseEvent | KeyboardEvent) {
      if (event instanceof KeyboardEvent && !['Enter', ' '].includes(event.key)) return;
      const tick = event.target as SVGTextElement;
      if (!controls.has(tick) || !tick.textContent) return;
      event.preventDefault();
      event.stopPropagation();
      choose.current(tick.textContent);
    }
    decorate();
    const observer = new MutationObserver(decorate);
    observer.observe(host, {childList: true, subtree: true});
    host.addEventListener('click', activate, true);
    host.addEventListener('keydown', activate, true);
    return () => {
      observer.disconnect();
      host.removeEventListener('click', activate, true);
      host.removeEventListener('keydown', activate, true);
      for (const tick of controls) {
        tick.classList.remove(clickableClass);
        tick.removeAttribute('role');
        tick.removeAttribute('tabindex');
        tick.removeAttribute('aria-pressed');
      }
    };
  }, [nodeId, titles, selected]);
}
