import {useLayoutEffect, useState} from 'react';
import {mapEditToolIsActive} from './typologyReviewMap';

/** Pause review for the lifetime of the native Map Editor tool. */
export function useMapEditorHandoff(mapId: string) {
  const [editing, setEditing] = useState(() => mapEditToolIsActive(mapId));
  useLayoutEffect(() => {
    let previous: boolean | undefined;
    function sync() {
      const active = mapEditToolIsActive(mapId);
      if (active === previous) return;
      previous = active;
      setEditing(active);
    }
    const observer = new MutationObserver(sync);
    observer.observe(document.getElementById('root') ?? document.body, {childList: true, subtree: true});
    sync();
    return () => observer.disconnect();
  }, [mapId]);
  return editing;
}

export const reviewHandoffStyles = `
.west-loop-review-scroll { flex: 1; min-height: 0; padding: 6px; overflow: auto; }
.west-loop-review-scroll[inert] { opacity: .32; }
.west-loop-review-lock {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: grid;
  place-items: center;
  padding: 10px;
}
.west-loop-review-lock > div {
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 9px 12px;
  border: 1px solid var(--curio-border-strong);
  border-radius: var(--curio-radius-sm);
  background: var(--curio-card-bg);
  box-shadow: 0 2px 8px var(--curio-border-strong);
}
.west-loop-review-lock svg { flex: none; }
.west-loop-review-lock p { margin: 2px 0 0; color: var(--curio-text-secondary); }
`;
