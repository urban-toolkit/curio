import {useEffect, useRef} from 'react';
import {currentReviewMap} from './typologyReviewMap';

export function reviewArrow(event: KeyboardEvent): 'issue' | 'match' | undefined {
  if (event.defaultPrevented || event.isComposing || event.repeat || event.shiftKey ||
      event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target instanceof Element && event.target.closest('input,textarea,select,[contenteditable]')) return;
  if (event.key === 'ArrowLeft') return 'issue';
  if (event.key === 'ArrowRight') return 'match';
}

/** Give the native map review shortcuts only while its canvas has focus. */
export function useReviewMapKeyboard(mapId: string, active: boolean, judge: (verdict: 'issue' | 'match') => boolean) {
  const current = useRef(judge);
  current.current = judge;

  useEffect(() => {
    if (!active) return;
    let ownedCanvas: HTMLCanvasElement | undefined;
    let earlierTabIndex: string | null = null;

    function restore() {
      if (ownedCanvas?.getAttribute('tabindex') === '0') {
        if (earlierTabIndex === null) ownedCanvas.removeAttribute('tabindex');
        else ownedCanvas.setAttribute('tabindex', earlierTabIndex);
      }
      ownedCanvas = undefined;
    }

    function pointerDown(event: PointerEvent) {
      if (event.button !== 0) return;
      const canvas = currentReviewMap(mapId)?.canvas;
      if (!canvas || event.target !== canvas) return;
      if (ownedCanvas !== canvas) {
        restore();
        earlierTabIndex = canvas.getAttribute('tabindex');
        ownedCanvas = canvas;
        canvas.tabIndex = 0;
      }
      canvas.focus({preventScroll:true});
    }

    function keyDown(event: KeyboardEvent) {
      const canvas = currentReviewMap(mapId)?.canvas;
      if (!canvas || event.target !== canvas || document.activeElement !== canvas) return;
      const verdict = reviewArrow(event);
      if (verdict && current.current(verdict)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }

    window.addEventListener('pointerdown', pointerDown, true);
    window.addEventListener('keydown', keyDown, true);
    return () => {
      window.removeEventListener('pointerdown', pointerDown, true);
      window.removeEventListener('keydown', keyDown, true);
      restore();
    };
  }, [mapId, active]);
}
