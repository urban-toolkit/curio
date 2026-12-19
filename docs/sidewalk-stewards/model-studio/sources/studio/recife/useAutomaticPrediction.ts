import React from 'react';

const FOCUS_DELAY_MS = 800;

/** Start once for a stable, eligible focus. Model actions still own execution and errors. */
export function useAutomaticPrediction(key: string, ready: boolean, stillFocused: () => boolean,
  apply: () => void) {
  const attempted = React.useRef('');
  const current = React.useRef({key, ready, stillFocused, apply});
  current.current = {key, ready, stillFocused, apply};
  React.useEffect(() => {
    if (!key || !ready || attempted.current === key) return;
    const timer = setTimeout(() => {
      const focus = current.current;
      if (focus.key !== key || !focus.ready || !focus.stillFocused()) return;
      attempted.current = key;
      focus.apply();
    }, FOCUS_DELAY_MS);
    return () => clearTimeout(timer);
  }, [key, ready]);
}
